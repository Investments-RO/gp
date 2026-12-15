#define _POSIX_C_SOURCE 200809L
#include "market.h"

void fail(const char *msg) {
    fprintf(stderr,"%s\n",msg);
    exit(EXIT_FAILURE);
}

double cpu(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t)) fail("CPU clock unavailable");
    return t.tv_sec+1e-9*t.tv_nsec;
}

void load(Market *m,char part) {
    char name[]="A.bin";
    name[0]=part;
    FILE *f=fopen(name,"rb");
    if (!f) fail(name);
    m->n=0;
    m->days=0;
    Bar row;
    size_t bytes;
    while ((bytes=fread(&row,1,sizeof row,f))) {
        if (bytes!=sizeof row || m->n>=MAXROWS) fail("Truncated or oversized input");
        int year=row.day/10000;
        if ((part=='A' && year!=2023 && year!=2024) || (part=='B' && year!=2025) ||
            (part=='C' && year!=2026) || row.minute<585 || row.minute>945 ||
            row.minute%15 || !(row.bid>0 && row.ask>=row.bid && row.next_bid>0 &&
            row.next_ask>=row.next_bid && row.ask<1e6 && row.next_ask<1e6))
            fail("Invalid session or quote");
        for (int j=0;j<NFEATURES;++j) if (!isfinite(row.f[j])) fail("Non-finite market input");
        const Bar *prev=m->n ? &m->data[m->n-1] : NULL;
        if (!prev || prev->day!=row.day) {
            if ((prev && row.day<=prev->day) || m->days==DAYS) fail("Session order");
            m->date[m->days++]=row.day;
        } else if (row.minute<=prev->minute || (row.minute==prev->minute+15 &&
                  (row.bid!=prev->next_bid || row.ask!=prev->next_ask)))
            fail("Discontinuous intraday execution");
        m->data[m->n++]=row;
        m->end[m->days-1]=m->n;
    }
    if (ferror(f) || !m->days || fclose(f)) fail("Cannot load market");
    memcpy(name+2,"reg",4);
    FILE *reg=fopen(name,"rb");
    if (!reg || fread(m->regime,1,m->days,reg)!=(size_t)m->days || fgetc(reg)!=EOF ||
        ferror(reg) || fclose(reg)) fail("Missing regime labels");
    uint32_t month[REGIMES]={0};
    for (int d=m->days-1;d>=0;--d) {
        int id=m->regime[d]-1;
        if (id<0) continue;
        if (id>=REGIMES) fail("Unknown regime");
        m->month_end[d]=month[id]!=m->date[d]/100;
        month[id]=m->date[d]/100;
        ++m->sessions[id];
    }
    for (int id=0;id<REGIMES;++id) if (m->sessions[id]<2) fail("Insufficient regime observations");
}

bool valid(const Program *p,int features) {
    if (p->n<1 || p->n>LIMIT || p->count<1 || p->count>OUTPUTS) return false;
    for (int i=0;i<p->n;++i) {
        Node x=p->node[i];
        if (x.op>=OPS || (x.op==INPUT && x.a>=features) || !isfinite(x.k)) return false;
        int n=arity(x.op);
        if ((n>0 && x.a>=i) || (n>1 && x.b>=i) || (n>2 && x.c>=i)) return false;
    }
    for (int j=0;j<p->count;++j) if (p->out[j]>=p->n) return false;
    return true;
}

int live_size(const Program *p,int root) {
    bool use[LIMIT]={0};
    use[root]=true;
    int total=0;
    for (int i=root;i>=0;--i) if (use[i]) {
        ++total;
        Node x=p->node[i];
        int n=arity(x.op);
        if (n>0) use[x.a]=true;
        if (n>1) use[x.b]=true;
        if (n>2) use[x.c]=true;
    }
    return total;
}

static inline void step(Program *p,const double *f,double *v,double *mem) {
    for (int j=0;j<p->n;++j) {
        Node x=p->node[j];
        double a=v[x.a],b=v[x.b],y;
        switch (x.op) {
            case INPUT: y=f[x.a]; break;
            case CONST: y=x.k; break;
            case ADD: y=a+b; break;
            case SUB: y=a-b; break;
            case MUL: y=a*b; break;
            case DIV: y=fabs(b)>1e-10 ? a/b : 0; break;
            case MIN: y=a<b?a:b; break;
            case MAX: y=a>b?a:b; break;
            case NEG: y=-a; break;
            case ABS: y=fabs(a); break;
            case TANH: y=tanh(a); break;
            case LOGABS: y=log1p(fabs(a)); break;
            case LT: y=a<b; break;
            case GT: y=a>b; break;
            case AND: y=a>0 && b>0; break;
            case OR: y=a>0 || b>0; break;
            case NOT: y=a<=0; break;
            case IF: y=a>0?b:v[x.c]; break;
            case LAG: y=mem[j]; mem[j]=a; break;
            case EMA: y=mem[j]+.125*(a-mem[j]); mem[j]=y; break;
            default: fail("Invalid instruction"); return;
        }
        v[j]=y>1e6?1e6:y< -1e6?-1e6:y;
    }
}

typedef struct {
    double equity,units,peak,dd,cost,mean,m2,worst,month_open,day_open,gains,losses;
    int trades,active,meaningful,days;
    bool touched,exposed;
} Account;

static inline void mark(Account *a) {
    if (a->equity>a->peak) a->peak=a->equity;
    double dd=1-a->equity/a->peak;
    if (dd>a->dd) a->dd=dd;
}

static inline void trade(Account *a,double exposure,double mid,double next,double fee,double close_fee,bool last) {
    double fraction=exposure>1?1:exposure< -1?-1:exposure;
    double target=a->equity*fraction/mid;
    double change=fabs(target-a->units);
    double paid=change*fee;
    if (change>1e-12) ++a->trades;
    a->touched |= target!=0;
    a->exposed |= fabs(fraction)>=.10;
    a->equity-=paid;
    a->cost+=paid;
    mark(a);
    a->equity+=target*(next-mid);
    a->units=target;
    if (last && target!=0) {
        ++a->trades;
        double exit_cost=fabs(target)*close_fee;
        a->equity-=exit_cost;
        a->cost+=exit_cost;
        a->units=0;
    }
    mark(a);
}

static inline double finish_day(Account *a,bool end) {
    if (!(a->equity>0) || !isfinite(a->equity)) fail("Non-positive NAV");
    double net=a->equity/a->day_open-1;
    a->day_open=a->equity;
    if (net>0) a->gains+=net;
    else a->losses-=net;
    double delta=net-a->mean;
    a->mean+=delta/(++a->days);
    a->m2+=delta*(net-a->mean);
    a->active+=a->touched;
    a->meaningful+=a->exposed;
    a->touched=false;
    a->exposed=false;
    if (end) {
        double ret=a->equity/a->month_open-1;
        if (ret<a->worst) a->worst=ret;
        a->month_open=a->equity;
    }
    return net;
}

static inline Score account_score(const Account *a,int size) {
    double sharpe=a->days>1 && a->m2>0 ? a->mean*sqrt(252.*(a->days-1)/a->m2) : NAN;
    return (Score){a->equity-1,a->dd,sharpe,a->worst,a->cost,a->trades,a->active,size,
                   a->gains,a->losses,a->meaningful};
}

void simulate(const Market *m,const Genome *g,int method,int count,Score *scores,Series *series,double cost,Conditional *conditions) {
    Program p=g->p;
    double values[LIMIT]={0},mem[LIMIT];
    Account ac[OUTPUTS]={0};
    Account grouped[REGIMES][OUTPUTS];
    for (int k=0;k<count;++k) {
        ac[k]=(Account){.equity=1,.peak=1,.month_open=1,.day_open=1,.worst=1};
        if (conditions) for (int j=0;j<REGIMES;++j) grouped[j][k]=ac[k];
    }
    int i=0;
    for (int d=0;d<m->days;++d) {
        int id=m->regime[d]-1;
        Account *part=conditions && id>=0 ? grouped[id] : NULL;
        if (method==SMCGP) p=g->p;
        memset(mem,0,p.n*sizeof(double));
        int first=i;
        for (;i<m->end[d];++i) {
            const Bar *b=&m->data[i];
            step(&p,b->f,values,mem);
            if (method==SMCGP) graph_step(&p,g,values,i-first+1);
            double mid=(b->ask+b->bid)*.5, next=(b->next_ask+b->next_bid)*.5;
            double fee=((b->ask-b->bid)*.5+mid*.000035)*cost;
            bool last=i+1==m->end[d] || m->data[i+1].minute>b->minute+15;
            double close_fee=((b->next_ask-b->next_bid)*.5+next*.000035)*cost;
            for (int k=0;k<count;++k) {
                int out=count==1 ? g->chosen : k;
                trade(&ac[k],values[p.out[out]],mid,next,fee,close_fee,last);
                if (part) trade(&part[k],values[p.out[out]],mid,next,fee,close_fee,last);
            }
        }
        for (int k=0;k<count;++k) {
            double net=finish_day(&ac[k],d+1==m->days || m->date[d]/100!=m->date[d+1]/100);
            if (part) finish_day(&part[k],m->month_end[d]);
            if (series) series[k].ret[d]=net;
        }
    }
    for (int k=0;k<count;++k) {
        int root=p.out[count==1 ? g->chosen : k];
        scores[k]=account_score(&ac[k],method==SMCGP?p.n:live_size(&p,root));
        if (conditions) for (int j=0;j<REGIMES;++j) {
            conditions[k].r[j]=account_score(&grouped[j][k],scores[k].size);
        }
    }
}

double latency(const Market *m,const Genome *g,int method) {
    Program p=g->p;
    double v[LIMIT]={0},mem[LIMIT]={0};
    volatile double used=0;
    double start=cpu();
    for (int pass=0;pass<5;++pass) {
        int i=0;
        for (int d=0;d<m->days;++d) {
            if (method==SMCGP) p=g->p;
            memset(mem,0,p.n*sizeof(double));
            int first=i;
            for (;i<m->end[d];++i) {
                step(&p,m->data[i].f,v,mem);
                used+=v[p.out[g->chosen]];
                if (method==SMCGP) graph_step(&p,g,v,i-first+1);
            }
        }
    }
    return (cpu()-start)*1e9/(5.*m->n);
}
