#define _POSIX_C_SOURCE 200809L
#define OPENSSL_API_COMPAT 0x10100000L
#include "market.h"
#include <openssl/md5.h>
#include <sys/resource.h>
#include <unistd.h>

enum { POP=64, FINAL=20, COUNT=2400, SECONDS=30 };
typedef struct { unsigned char bytes[16]; } Digest;
typedef struct { Genome g; Score score; Digest fingerprint; Conditional conditions; } Candidate;
typedef struct { Candidate item; Digest nodes[LIMIT]; double strongest[REGIMES]; } Parent;
typedef struct {
    Genome g;
    double seconds;
    uint64_t evals,attempts;
    bool inherited;
    double improvement;
    Score train,train_stress,validation,stress;
} Arrival;
typedef struct {
    int method,assisted,random,seed,timed;
    uint64_t evals,distinct,invalid,attempts;
    uint64_t nodes;
    double seconds,discovery,wall_s;
    long rss,search_kb;
    Candidate winner;
    Score validation;
    int admitted;
    Arrival first[REGIMES];
} Decision;
static const char *methods[METHODS]={"Tree GP","STGP","LGP","MEP","GEP","CGP","PDGP","GE",
    "TAG3P","PushGP","GSGP","Meta-GP","SMCGP"};
static Market a,b,c;
static Parent pool[POP];
static Candidate finalists[FINAL];
static int nf,np;
typedef struct { Digest key; bool occupied; } Entry;
static Entry *seen;
static size_t capacity;

static int compare(const void *p,const void *q) {
    return memcmp(p,q,sizeof(Digest));
}

static Entry *slot_for(Digest key) {
    uint64_t hash;
    memcpy(&hash,key.bytes,sizeof hash);
    size_t i=hash&(capacity-1);
    while (seen[i].occupied && compare(&key,&seen[i].key)) i=(i+1)&(capacity-1);
    return &seen[i];
}

static bool remember(Decision *d,Digest key) {
    if (2*d->distinct>=capacity) {
        size_t old_capacity=capacity;
        Entry *old=seen;
        capacity=capacity ? 2*capacity : 4096;
        seen=calloc(capacity,sizeof *seen);
        if (!seen) fail("Cannot grow diversity ledger");
        for (size_t i=0;i<old_capacity;++i) if (old[i].occupied) *slot_for(old[i].key)=old[i];
        free(old);
    }
    Entry *entry=slot_for(key);
    if (entry->occupied) return false;
    *entry=(Entry){key,true};
    ++d->distinct;
    return true;
}

static bool contains(const Parent *parent,const Digest *id) {
    for (int i=0;i<parent->item.g.p.n;++i)
        if (!compare(id,&parent->nodes[i])) return true;
    return false;
}

static void record(Decision *d,const Genome *g,Digest *ids,Digest *nodes,bool *qualifies,
                   const Parent *left,const Parent *right) {
    const Program *p=&g->p;
    bool reused[LIMIT]={false};
    for (int i=0;i<p->n;++i) {
        Node x=p->node[i];
        MD5_CTX ctx;
        MD5_Init(&ctx);
        if (x.op<=CONST) MD5_Update(&ctx,&x,sizeof x);
        else {
            MD5_Update(&ctx,&x.op,1);
            MD5_Update(&ctx,&nodes[x.a],sizeof(Digest));
            if (arity(x.op)>1) MD5_Update(&ctx,&nodes[x.b],sizeof(Digest));
            if (arity(x.op)>2) MD5_Update(&ctx,&nodes[x.c],sizeof(Digest));
        }
        MD5_Final(nodes[i].bytes,&ctx);
        if (left && !d->random && x.op>CONST) {
            reused[i]=reused[x.a] || (arity(x.op)>1 && reused[x.b]) || (arity(x.op)>2 && reused[x.c]) ||
                contains(left,&nodes[i]) || contains(right,&nodes[i]);
        }
    }
    for (int j=0;j<p->count;++j) {
        ids[j]=nodes[p->out[j]];
        if (d->method==SMCGP) MD5((const unsigned char*)g->gene,g->len*sizeof(uint16_t),ids[j].bytes);
        bool novel=remember(d,ids[j]);
        qualifies[j]=novel && left && (d->random || reused[p->out[j]]);
        ++d->evals;
    }
}

static double quality(Score s) {
    return s.net-s.dd;
}

static bool gate(Score s,int days,bool stress) {
    return s.net>=(stress?.01:.02) && s.dd<=.08 && s.meaningful>=10 && 4*s.meaningful>=days &&
        s.gains>0 && s.gains>=(stress?1.10:1.30)*s.losses && isfinite(s.sharpe) && s.sharpe>=(stress?.5:1.);
}

static bool eligible(Score s,int days) {
    return gate(s,days,false);
}

static bool ahead(Score s,Score other) {
    if (s.net!=other.net) return s.net>other.net;
    if (s.dd!=other.dd) return s.dd<other.dd;
    if (s.size!=other.size) return s.size<other.size;
    return s.cost<other.cost;
}

static bool dominates(Score x,Score y) {
    return x.net>=y.net && x.dd<=y.dd && x.worst>=y.worst && x.size<=y.size && x.cost<=y.cost &&
           (x.net>y.net || x.dd<y.dd || x.worst>y.worst || x.size<y.size || x.cost<y.cost);
}

static bool prefer(Score x,Score y,Rng *r) {
    if (dominates(x,y)) return true;
    if (dominates(y,x)) return false;
    return rnd(r,2) ? ahead(x,y) : rnd(r,2)!=0;
}

static int choose(Rng *r,bool best,int goal) {
    int i=rnd(r,np),j=rnd(r,np);
    return prefer(pool[i].item.conditions.r[goal],pool[j].item.conditions.r[goal],r)==best ? i : j;
}

static void archive(Decision *d,const Genome *g,int k,Score s,const Digest *id,double elapsed) {
    if (!eligible(s,a.days)) return;
    if (d->discovery<0) d->discovery=elapsed;
    if (nf==FINAL && !ahead(s,finalists[FINAL-1].score)) return;
    int index=0;
    for (int i=0;i<nf;++i) {
        const Score *prior=&finalists[i].score;
        if (!compare(id,&finalists[i].fingerprint)) return;
        if (s.net==prior->net && s.dd==prior->dd && s.cost==prior->cost &&
            s.trades==prior->trades && s.worst==prior->worst) {
            if (s.size<prior->size) {
                finalists[i]=(Candidate){.g=*g,.score=s,.fingerprint=*id};
                finalists[i].g.chosen=k;
            }
            return;
        }
        if (!ahead(s,finalists[i].score)) ++index;
    }
    if (nf<FINAL) ++nf;
    memmove(finalists+index+1,finalists+index,(nf-index-1)*sizeof(Candidate));
    finalists[index]=(Candidate){.g=*g,.score=s,.fingerprint=*id};
    finalists[index].g.chosen=k;
}

static double wall(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC,&t)) fail("Monotonic clock unavailable");
    return t.tv_sec+1e-9*t.tv_nsec;
}

static void discover(Decision *d,const Genome *g,const Conditional *train,double start,
                     const bool *qualifies,const Parent *left,const Parent *right) {
    if (!left) return;
    bool pending=false,pass[REGIMES][OUTPUTS]={{false}};
    int n=g->p.count;
    double baseline[REGIMES];
    for (int j=0;j<REGIMES;++j) if (!d->first[j].evals) {
        baseline[j]=fmax(left->strongest[j],right->strongest[j]);
        for (int k=0;k<n;++k) if (qualifies[k] && eligible(train[k].r[j],a.sessions[j]) &&
                quality(train[k].r[j])-baseline[j]>=.0025) {
            pass[j][k]=true;
            pending=true;
        }
    }
    if (!pending) return;
    Conditional train_stress[OUTPUTS],validation[OUTPUTS],stress[OUTPUTS];
    Score all[OUTPUTS];
    simulate(&a,g,d->method,n,all,NULL,2,train_stress);
    pending=false;
    for (int j=0;j<REGIMES;++j) for (int k=0;k<n;++k) if (pass[j][k]) {
        pass[j][k]=gate(train_stress[k].r[j],a.sessions[j],true);
        pending|=pass[j][k];
    }
    if (!pending) return;
    simulate(&b,g,d->method,n,all,NULL,1,validation);
    simulate(&b,g,d->method,n,all,NULL,2,stress);
    double elapsed=cpu()-start;
    if (d->timed && elapsed>SECONDS) return;
    for (int j=0;j<REGIMES;++j) {
        Arrival *x=&d->first[j];
        if (x->evals) continue;
        for (int k=0;k<n;++k) {
            if (!pass[j][k]) continue;
            ++x->attempts;
            if (!eligible(validation[k].r[j],b.sessions[j]) || !gate(stress[k].r[j],b.sessions[j],true)) continue;
            x->g=*g;
            x->g.chosen=k;
            x->seconds=elapsed;
            x->evals=d->evals;
            x->inherited=!d->random;
            x->improvement=quality(train[k].r[j])-baseline[j];
            x->train=train[k].r[j];
            x->train_stress=train_stress[k].r[j];
            x->validation=validation[k].r[j];
            x->stress=stress[k].r[j];
            break;
        }
    }
}

static void search(Decision *d,const char *prefix) {
    char name[256];
    snprintf(name,sizeof name,"%s.progress",prefix);
    FILE *progress=fopen(name,"w");
    if (!progress) fail("Cannot write progress");
    fprintf(progress,"target_s,cpu_s,evaluations,attempts,invalid,admissible_leaders,best_net,qualified_conditions\n");
    const int checkpoints[]={1,5,10,20,SECONDS};
    int checkpoint=0;
    Rng r={UINT64_C(0xc81a5e8e91bf3617) ^ ((uint64_t)(d->seed+1)*UINT64_C(0x9e3779b97f4a7c15))};
    const int m=d->method, inputs=d->assisted ? 32 : 16;
    d->discovery=-1;
    double began=wall(),start=cpu();
    while (d->timed ? d->seconds<SECONDS : d->evals<COUNT) {
        int goal=(d->attempts+d->seed)%REGIMES;
        Genome g={0};
        const Parent *left=NULL,*right=NULL;
        if (np==POP && rnd(&r,10)) {
            left=&pool[choose(&r,true,goal)];
            right=&pool[choose(&r,true,goal)];
        }
        const Genome *mother=left && !d->random ? &left->item.g : NULL;
        const Genome *father=right && !d->random ? &right->item.g : NULL;
        ++d->attempts;
        bool ok=(m==TREE || m==STGP || m==GE || m==TAG3P || m==GSGP || m==META ?
              tree_make : graph_make)(&g,m,inputs,&r,mother,father);
        if (ok && !valid(&g.p,inputs)) fail("Malformed compiled program");
        if (ok) {
            Score scores[OUTPUTS];
            Conditional train[OUTPUTS];
            simulate(&a,&g,m,g.p.count,scores,NULL,1,train);
            d->nodes+=(uint64_t)g.p.n*a.n;
            Digest ids[OUTPUTS],nodes[LIMIT];
            bool qualifies[OUTPUTS];
            record(d,&g,ids,nodes,qualifies,left,right);
            double elapsed=cpu()-start;
            discover(d,&g,train,start,qualifies,left,right);
            int best=0;
            for (int k=0;k<g.p.count;++k) {
                archive(d,&g,k,scores[k],&ids[k],elapsed);
                if (ahead(train[k].r[goal],train[best].r[goal])) best=k;
            }
            g.chosen=best;
            bool filling=np<POP;
            int slot=filling ? np++ : choose(&r,false,goal);
            Parent *dest=&pool[slot];
            if (filling || prefer(train[best].r[goal],dest->item.conditions.r[goal],&r)) {
                dest->item=(Candidate){g,scores[best],ids[best],train[best]};
                memcpy(dest->nodes,nodes,g.p.n*sizeof *nodes);
                for (int j=0;j<REGIMES;++j) {
                    dest->strongest[j]=quality(train[0].r[j]);
                    for (int k=1;k<g.p.count;++k)
                        dest->strongest[j]=fmax(dest->strongest[j],quality(train[k].r[j]));
                }
            }
        } else ++d->invalid;
        d->seconds=cpu()-start;
        if ((d->timed && checkpoint<5 && d->seconds>=checkpoints[checkpoint]) ||
            (!d->timed && d->evals>=COUNT)) {
            int hits=0;
            for (int j=0;j<REGIMES;++j) hits+=d->first[j].evals>0;
            fprintf(progress,"%d,%.9g,%"PRIu64",%"PRIu64",%"PRIu64",%d,%.12g,%d\n",
                    d->timed ? checkpoints[checkpoint++] : 0,d->seconds,d->evals,d->attempts,
                    d->invalid,nf,nf ? finalists[0].score.net : 0.,hits);
            fflush(progress);
        }
    }
    d->wall_s=wall()-began;
    struct rusage usage;
    if (getrusage(RUSAGE_SELF,&usage)) fail("Missing search resource counters");
    d->search_kb=usage.ru_maxrss;
    if (ferror(progress) || fclose(progress)) fail("Cannot record learning curve");
    if (!d->timed && d->evals!=COUNT) fail("Unequal evaluations");
    free(seen);
    snprintf(name,sizeof name,"%s.selection",prefix);
    FILE *audit=fopen(name,"w");
    if (!audit) fail("Cannot save selection");
    fprintf(audit,"rank_a,digest,a,a_dd,a_days,b,b_dd,b_days,complexity,eligible\n");
    for (int i=0;i<nf;++i) {
        Score s;
        Candidate *x=&finalists[i];
        simulate(&b,&x->g,m,1,&s,NULL,1,NULL);
        bool pass=eligible(s,b.days);
        fprintf(audit,"%d,",i+1);
        for (int j=0;j<16;++j) fprintf(audit,"%02x",x->fingerprint.bytes[j]);
        fprintf(audit,",%.17g,%.17g,%d,%.17g,%.17g,%d,%d,%d\n",x->score.net,x->score.dd,
                x->score.active,s.net,s.dd,s.active,s.size,pass);
        if (pass && (!d->admitted || ahead(s,d->validation))) {
            d->winner=*x;
            d->validation=s;
            d->admitted=1;
        }
    }
    if (ferror(audit) || fclose(audit)) fail("Cannot save finalists");
    if (getrusage(RUSAGE_SELF,&usage)) fail("Missing resource counters");
    d->rss=usage.ru_maxrss;
    char target[256];
    snprintf(name,sizeof name,"%s.pending",prefix);
    snprintf(target,sizeof target,"%s.frozen",prefix);
    FILE *fp=fopen(name,"wb");
    if (!fp || fwrite(d,sizeof *d,1,fp)!=1 || fclose(fp) || rename(name,target))
        fail("Cannot seal selection");
}

static void prefix(FILE *f,const Decision *d) {
    fprintf(f,"%s,%s,%s,%d,%s,",d->assisted?"assisted":"raw",methods[d->method],
        d->random?"random":"gp",d->seed,d->timed?"time":"count");
}

static void daily(FILE *out,const Decision *d,const char *baseline,Series *s) {
    for (int i=0;i<c.days;++i) {
        if (d) prefix(out,d);
        else fprintf(out,"both,%s,control,0,time,",baseline);
        fprintf(out,"%u,%.17g\n",c.date[i],s->ret[i]);
    }
}

static void controls(FILE *out) {
    Series series={0};
    daily(out,NULL,"Cash",&series);
    const Bar *open=&c.data[0];
    double previous=open->ask+.000035*(open->bid+open->ask)*.5;
    for (int d=0;d<c.days;++d) {
        const Bar *last=&c.data[c.end[d]-1];
        double mid=(last->next_bid+last->next_ask)*.5;
        double price=d+1==c.days ? last->next_bid-.000035*mid : mid;
        series.ret[d]=price/previous-1;
        previous=price;
    }
    daily(out,NULL,"Hold",&series);
    Genome g={0};
    Score s;
    g.p=(Program){.n=3,.count=1,.out={2},.node={{.op=INPUT},{.op=CONST},
        {.op=GT,.a=0,.b=1}}};
    simulate(&c,&g,TREE,1,&s,&series,1,NULL);
    daily(out,NULL,"Trend",&series);
}

static void report_arrivals(FILE *out,const Decision *d) {
    for (int j=0;j<REGIMES;++j) {
        const Arrival *x=&d->first[j];
        Conditional base={0},stress={0};
        bool confirmed=false;
        if (x->evals) {
            Score unused;
            if (!valid(&x->g.p,d->assisted?32:16) || x->g.chosen<0 || x->g.chosen>=x->g.p.count)
                fail("Invalid discovery");
            simulate(&c,&x->g,d->method,1,&unused,NULL,1,&base);
            simulate(&c,&x->g,d->method,1,&unused,NULL,2,&stress);
            confirmed=eligible(base.r[j],c.sessions[j]) && gate(stress.r[j],c.sessions[j],true);
        }
        prefix(out,d);
        fprintf(out,"%d,%d,%.15g,%"PRId64",%"PRIu64",%.17g,%.17g,%.17g,%.17g,%.17g,%d,%d,%.17g,%.17g",
                j+1,x->evals>0,x->evals?x->seconds:-1.,x->evals?(int64_t)x->evals:INT64_C(-1),
                x->attempts,x->train.net,x->validation.net,x->stress.net,base.r[j].net,
                stress.r[j].net,confirmed,x->inherited,x->improvement,x->train_stress.net);
        const Score *levels[]={&x->train,&x->train_stress,&x->validation,&x->stress,&base.r[j],&stress.r[j]};
        for (int i=0;i<6;++i) {
            const Score *s=levels[i];
            fprintf(out,",%.17g,%d,%.17g,%.17g,%.17g",s->dd,s->meaningful,s->gains,s->losses,s->sharpe);
        }
        fputc('\n',out);
    }
}

static void score_file(const char *file,FILE *results,FILE *returns,FILE *programs,FILE *arrivals) {
    Decision d;
    FILE *fp=fopen(file,"rb");
    if (!fp || fread(&d,sizeof d,1,fp)!=1 || fgetc(fp)!=EOF || fclose(fp)) fail("Invalid selection");
    report_arrivals(arrivals,&d);
    Series series={0};
    Score s={.sharpe=NAN},stress={0};
    double ns=0;
    if (d.admitted) {
        Genome *g=&d.winner.g;
        if (!valid(&g->p,d.assisted?32:16) || g->chosen<0 || g->chosen>=g->p.count)
            fail("Invalid frozen program");
        simulate(&c,g,d.method,1,&s,&series,1,NULL);
        simulate(&c,g,d.method,1,&stress,NULL,2,NULL);
        ns=latency(&c,g,d.method);
        prefix(programs,&d);
        fprintf(programs,"%d,",g->p.out[g->chosen]);
        for (int i=0;i<g->p.n;++i) {
            Node x=g->p.node[i];
            fprintf(programs,"%s%d:%u:%u:%u:%.9g",i?" ":"",x.op,x.a,x.b,x.c,x.k);
        }
        fputc(',',programs);
        if (d.method==SMCGP)
            for (int i=150;i<160;++i) fprintf(programs,"%s%u",i==150?"":" ",g->gene[i]);
        fputc('\n',programs);
    }
    daily(returns,&d,NULL,&series);
    prefix(results,&d);
    fprintf(results,"%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%d,%"PRIu64",%"PRIu64",%"PRIu64",%"PRIu64",%.12g,%.12g,%ld,%d,%.12g,%d,%.12g,%ld,%"PRIu64",%"PRIu64"\n",
            d.winner.score.net,d.validation.net,s.net,s.dd,s.sharpe,stress.net,s.trades,d.evals,
            d.distinct,d.invalid,d.attempts,d.seconds,ns,d.rss,s.size,d.discovery,d.admitted,
            d.wall_s,d.search_kb,d.evals*(uint64_t)a.n,d.nodes);
}

static int number(const char *s,int max) {
    char *end;
    long v=strtol(s,&end,10);
    if (!*s || *end || v<0 || v>max) fail("Invalid run parameter");
    return (int)v;
}

int main(int argc,char **argv) {
    if (argc==8 && !strcmp(argv[1],"search")) {
        Decision d={.method=number(argv[2],METHODS-1),.assisted=number(argv[3],1),
            .random=number(argv[4],1),.seed=number(argv[5],39),.timed=number(argv[6],1)};
        if (strlen(argv[7])>220) fail("Path too long");
        load(&a,'A');
        load(&b,'B');
        search(&d,argv[7]);
        return 0;
    }
    if (argc!=3 || strcmp(argv[1],"score")) fail("Expected search or score");
    load(&a,'A');
    load(&c,'C');
    if (chdir(argv[2])) fail("Missing release directory");
    FILE *out=fopen("results.csv","w"),*ret=fopen("daily.csv","w"),*programs=fopen("programs.csv","w");
    FILE *arrivals=fopen("discovery.csv","w");
    if (!out || !ret || !programs || !arrivals) fail("Cannot save returns");
    fprintf(arrivals,"track,method,mode,seed,budget,regime,hit,seconds,evals,attempts,a,b,b_stress,c,c_stress,confirmed,inherited,improvement,a_stress");
    const char *levels[]={"a","a_stress","b","b_stress","c","c_stress"};
    for (int i=0;i<6;++i) {
        const char *s=levels[i];
        fprintf(arrivals,",%s_dd,%s_days,%s_gains,%s_losses,%s_sharpe",s,s,s,s,s);
    }
    fputc('\n',arrivals);
    fprintf(out,"track,method,mode,seed,budget,a,b,c,dd,sharpe,stress,trades,evals,unique,invalid,attempts,seconds,latency_ns,rss_kb,complexity,discovery_s,admitted,wall_s,search_kb,bar_steps,nodes\n");
    fprintf(ret,"track,method,mode,seed,budget,day,ret\n");
    fprintf(programs,"track,method,mode,seed,budget,root,nodes,modifiers\n");
    controls(ret);
    char path[256];
    int count=0;
    while (fgets(path,sizeof path,stdin)) {
        path[strcspn(path,"\r\n")]=0;
        score_file(path,out,ret,programs,arrivals);
        ++count;
    }
    if (count!=2080 || ferror(stdin) || ferror(out) || ferror(ret) || ferror(programs) ||
        ferror(arrivals) || fclose(out) || fclose(ret) || fclose(programs) || fclose(arrivals)) fail("Incomplete release");
    return 0;
}
