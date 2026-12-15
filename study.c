#define _POSIX_C_SOURCE 200809L
#define OPENSSL_API_COMPAT 0x10100000L
#include "market.h"
#include <openssl/md5.h>
#include <sys/resource.h>
#include <unistd.h>

enum { POP=64, FINAL=20, COUNT=2400, SECONDS=30 };
typedef struct { unsigned char bytes[16]; } Digest;
typedef struct { Genome g; Score score; Digest fingerprint; Conditional conditions; } Candidate;
typedef struct {
    Genome g;
    double seconds;
    uint64_t evals,attempts;
    bool inherited;
    Score train,validation,stress;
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
static Candidate pool[POP], finalists[FINAL];
static int nf,np;
static Digest *seen;
static size_t capacity;

static int compare(const void *p,const void *q) {
    return memcmp(p,q,sizeof(Digest));
}

static void record(Decision *d,const Genome *g,Digest *ids) {
    const Program *p=&g->p;
    Digest nodes[LIMIT];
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
    }
    if (d->evals+p->count>capacity) {
        capacity=capacity ? 2*capacity : 4096;
        Digest *grown=realloc(seen,capacity*sizeof *seen);
        if (!grown) fail("Cannot grow diversity ledger");
        seen=grown;
    }
    for (int j=0;j<p->count;++j) {
        ids[j]=nodes[p->out[j]];
        if (d->method==SMCGP) MD5((const unsigned char*)g->gene,g->len*sizeof(uint16_t),ids[j].bytes);
        seen[d->evals++]=ids[j];
    }
}

static bool eligible(Score s,int days) {
    return s.net>0 && s.dd<=.15 && 10*s.active>=days;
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
    return prefer(pool[i].conditions.r[goal],pool[j].conditions.r[goal],r)==best ? i : j;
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

static void discover(Decision *d,const Genome *g,const Conditional *train,double start,bool inherited) {
    bool pending=false;
    int n=g->p.count;
    for (int j=0;j<REGIMES;++j) if (!d->first[j].evals)
        for (int k=0;k<n;++k) if (eligible(train[k].r[j],a.sessions[j])) pending=true;
    if (!pending) return;
    Conditional validation[OUTPUTS],stress[OUTPUTS];
    Score all[OUTPUTS];
    simulate(&b,g,d->method,n,all,NULL,1,validation);
    simulate(&b,g,d->method,n,all,NULL,2,stress);
    double elapsed=cpu()-start;
    if (d->timed && elapsed>SECONDS) return;
    for (int j=0;j<REGIMES;++j) {
        Arrival *x=&d->first[j];
        if (x->evals) continue;
        for (int k=0;k<n;++k) {
            if (!eligible(train[k].r[j],a.sessions[j])) continue;
            ++x->attempts;
            if (!eligible(validation[k].r[j],b.sessions[j]) || !eligible(stress[k].r[j],b.sessions[j])) continue;
            x->g=*g;
            x->g.chosen=k;
            x->seconds=elapsed;
            x->evals=d->evals;
            x->inherited=inherited;
            x->train=train[k].r[j];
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
    fprintf(progress,"target_s,cpu_s,evaluations,attempts,invalid,admissible_leaders,best_net\n");
    const int checkpoints[]={1,5,10,20,SECONDS};
    int checkpoint=0;
    Rng r={UINT64_C(0xbec9a35172f981d1) ^ ((uint64_t)(d->seed+1)*UINT64_C(0x9e3779b97f4a7c15))};
    const int m=d->method, inputs=d->assisted ? 32 : 16;
    d->discovery=-1;
    double began=wall(),start=cpu();
    while (d->timed ? d->seconds<SECONDS : d->evals<COUNT) {
        int goal=(d->attempts+d->seed)%REGIMES;
        Genome g={0};
        const Genome *mother=NULL,*father=NULL;
        if (!d->random && np==POP && rnd(&r,10)) {
            mother=&pool[choose(&r,true,goal)].g;
            father=&pool[choose(&r,true,goal)].g;
        }
        ++d->attempts;
        bool ok=(m==TREE || m==STGP || m==GE || m==TAG3P || m==GSGP || m==META ?
              tree_make : graph_make)(&g,m,inputs,&r,mother,father);
        if (ok && !valid(&g.p,inputs)) fail("Malformed compiled program");
        if (ok) {
            Score scores[OUTPUTS];
            Conditional train[OUTPUTS];
            simulate(&a,&g,m,g.p.count,scores,NULL,1,train);
            d->nodes+=(uint64_t)g.p.n*a.n;
            Digest ids[OUTPUTS];
            record(d,&g,ids);
            double elapsed=cpu()-start;
            discover(d,&g,train,start,mother!=NULL);
            int best=0;
            for (int k=0;k<g.p.count;++k) {
                archive(d,&g,k,scores[k],&ids[k],elapsed);
                if (ahead(train[k].r[goal],train[best].r[goal])) best=k;
            }
            if (!d->random) {
                g.chosen=best;
                int slot;
                if (np<POP) slot=np++;
                else slot=choose(&r,false,goal);
                if (np<POP || pool[slot].g.p.n==0 ||
                    prefer(train[best].r[goal],pool[slot].conditions.r[goal],&r))
                    pool[slot]=(Candidate){g,scores[best],ids[best],train[best]};
            }
        } else ++d->invalid;
        d->seconds=cpu()-start;
        if ((d->timed && checkpoint<5 && d->seconds>=checkpoints[checkpoint]) ||
            (!d->timed && d->evals>=COUNT)) {
            fprintf(progress,"%d,%.9g,%"PRIu64",%"PRIu64",%"PRIu64",%d,%.12g\n",
                    d->timed ? checkpoints[checkpoint++] : 0,d->seconds,d->evals,d->attempts,
                    d->invalid,nf,nf ? finalists[0].score.net : 0.);
            fflush(progress);
        }
    }
    d->wall_s=wall()-began;
    struct rusage usage;
    if (getrusage(RUSAGE_SELF,&usage)) fail("Missing search resource counters");
    d->search_kb=usage.ru_maxrss;
    if (ferror(progress) || fclose(progress)) fail("Cannot record learning curve");
    if (!d->timed && d->evals!=COUNT) fail("Unequal evaluations");
    qsort(seen,d->evals,sizeof(Digest),compare);
    for (uint64_t i=0;i<d->evals;++i)
        if (!i || compare(&seen[i-1],&seen[i])) ++d->distinct;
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
            confirmed=eligible(base.r[j],c.sessions[j]) && eligible(stress.r[j],c.sessions[j]);
        }
        prefix(out,d);
        fprintf(out,"%d,%d,%.15g,%"PRId64",%"PRIu64",%.17g,%.17g,%.17g,%.17g,%.17g,%d,%d\n",
                j+1,x->evals>0,x->evals?x->seconds:-1.,x->evals?(int64_t)x->evals:INT64_C(-1),
                x->attempts,x->train.net,x->validation.net,x->stress.net,base.r[j].net,
                stress.r[j].net,confirmed,x->inherited);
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
            .random=number(argv[4],1),.seed=number(argv[5],99),.timed=number(argv[6],1)};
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
    fprintf(arrivals,"track,method,mode,seed,budget,regime,hit,seconds,evals,attempts,a,b,b_stress,c,c_stress,confirmed,inherited\n");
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
    if (count!=5200 || ferror(stdin) || ferror(out) || ferror(ret) || ferror(programs) ||
        ferror(arrivals) || fclose(out) || fclose(ret) || fclose(programs) || fclose(arrivals)) fail("Incomplete release");
    return 0;
}
