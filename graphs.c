#include "gp.h"

enum {
    CODE, A, B, C, DEST, WIDTH,
    REGS=8, INSTRUCTIONS=24, EXPRESSIONS=24, HEAD=12, KARVA=3*HEAD+1,
    ROWS=6, COLS=5, GRID=ROWS*COLS, MODIFIERS=2, PUSH_LEN=48
};
enum { WIRE=OPS, DUP, SWAP, POP, BOOL_DUP, BOOL_SWAP, BOOL_POP, TO_REAL,
       QUOTE, DO_CODE, EXEC_SWAP, PUSH_END };
_Static_assert((int)EXPRESSIONS <= OUTPUTS && GRID+MODIFIERS <= LIMIT && (int)KARVA <= LIMIT &&
               (int)PUSH_LEN <= LIMIT && REGS+INSTRUCTIONS <= LIMIT && WIDTH*PUSH_LEN <= GENES,
               "graph chromosome capacity");

static int length(int m) {
    switch (m) {
        case LGP: return REGS+INSTRUCTIONS;
        case MEP: return EXPRESSIONS;
        case GEP: return KARVA;
        case CGP: case PDGP: return GRID;
        case SMCGP: return GRID+MODIFIERS;
        case PUSH: return PUSH_LEN;
        default: return 0;
    }
}

static Node terminal(const uint16_t *d) {
    if (d[CODE]==INPUT) return (Node){.op=INPUT, .a=d[A]};
    return (Node){.op=CONST, .k=((int)d[A]-200)/100.f};
}

static Node operation(int op, int a, int b, int c) {
    const int n=arity(op);
    return (Node){.op=op, .a=a, .b=n>=2 ? b : 0, .c=n==3 ? c : 0};
}

static int symbol(int m, int i, Rng *r) {
    if ((m==LGP && i<REGS) || (m==MEP && !i) || (m==GEP && i>=HEAD) ||
        ((m==CGP || m==PDGP || m==SMCGP) && i<ROWS) || (m==PUSH && !i))
        return rnd(r,5) ? INPUT : CONST;
    if (m==PDGP && rnd(r,5)==0) return WIRE;
    if (m==PUSH && rnd(r,7)==0) return DUP+rnd(r,PUSH_END-DUP);
    if (m!=PDGP && !((m==CGP || m==SMCGP) && i>=GRID-MODIFIERS)) {
        int pct=m==PUSH ? 44 : m==GEP ? 34 : m==MEP ? 30 : 18;
        if (rnd(r,100)<(unsigned)pct) return rnd(r,5) ? INPUT : CONST;
    }
    return ADD+rnd(r,OPS-ADD);
}

static int source_count(int m, int i) {
    if (m==LGP) return REGS;
    if (m==PDGP) return ROWS;
    if (m==CGP) return (i/ROWS)*ROWS;
    return i;
}

static void random_gene(uint16_t *d, int m, int i, int features, Rng *r) {
    memset(d,0,WIDTH*sizeof *d);
    if (m==SMCGP && i>=GRID) {
        int target=GRID-1-(i-GRID);
        d[CODE]=rnd(r,GRID);
        d[A]=1+rnd(r,target);
        d[B]=1+rnd(r,target);
        d[C]=1+rnd(r,16);
        d[DEST]=rnd(r,3);
        return;
    }
    int op=d[CODE]=symbol(m,i,r);
    if (m==LGP) d[DEST]=rnd(r,REGS);
    if (op<=CONST) {
        d[A]=rnd(r,op==INPUT ? features : 401);
    } else if (m==MEP || m==LGP || m==PDGP || m==CGP || m==SMCGP) {
        int sources=source_count(m,i);
        for (int j=0; j<arity(op); ++j) d[A+j]=rnd(r,sources);
    }
}

static int neighbor(int i, int offset) {
    return (i/ROWS-1)*ROWS+(i%ROWS+offset)%ROWS;
}

static void graft(Genome *g, const Genome *mate, int root) {
    bool take[GRID]={false};
    take[root]=true;
    for (int i=root; i>=0; --i) {
        if (!take[i]) continue;
        const uint16_t *d=mate->gene+WIDTH*i;
        memcpy(g->gene+WIDTH*i,d,WIDTH*sizeof *d);
        for (int j=0; j<arity(d[CODE]); ++j) take[neighbor(i,d[A+j])]=true;
    }
}

static void vary(Genome *g, int m, int features, Rng *r, const Genome *mate) {
    int n=g->len/WIDTH;
    if (rnd(r,2)) {
        if (m==PDGP) {
            graft(g,mate,ROWS+rnd(r,GRID-ROWS));
        } else {
            int left=rnd(r,n), size=1+rnd(r,n-left);
            memcpy(g->gene+left*WIDTH,mate->gene+left*WIDTH,size*WIDTH*sizeof *g->gene);
        }
    }
    int edits=1+rnd(r,3);
    while (edits--) {
        int i=rnd(r,n);
        uint16_t *d=g->gene+i*WIDTH;
        if ((m==CGP || m==SMCGP || m==PDGP) && i<GRID && i>=ROWS &&
            d[CODE]>CONST && rnd(r,2)) {
            int operand=A+rnd(r,arity(d[CODE]));
            d[operand]=rnd(r,source_count(m,i));
        } else {
            random_gene(d,m,i,features,r);
        }
    }
}

static void compact(Program *p, int output) {
    bool active[LIMIT]={false};
    uint8_t map[LIMIT]={0};
    active[output]=true;
    for (int i=output; i>=0; --i) {
        if (!active[i]) continue;
        Node x=p->node[i];
        int n=arity(x.op);
        if (n>0) active[x.a]=true;
        if (n>1) active[x.b]=true;
        if (n>2) active[x.c]=true;
    }
    int count=0;
    for (int i=0; i<=output; ++i) {
        if (!active[i]) continue;
        Node x=p->node[i];
        int n=arity(x.op);
        if (n>0) x.a=map[x.a];
        if (n>1) x.b=map[x.b];
        if (n>2) x.c=map[x.c];
        map[i]=count;
        p->node[count++]=x;
    }
    p->out[0]=map[output];
    p->count=1;
    memset(p->node+count,0,(p->n-count)*sizeof *p->node);
    p->n=count;
}

static void linear(Genome *g, int m) {
    Program *p=&g->p;
    int reg[REGS]={0};
    p->n=g->len/WIDTH;
    for (int i=0; i<p->n; ++i) {
        const uint16_t *d=g->gene+i*WIDTH;
        int op=d[CODE];
        if (op<=CONST) p->node[i]=terminal(d);
        else if (m==LGP) p->node[i]=operation(op,reg[d[A]],reg[d[B]],reg[d[C]]);
        else p->node[i]=operation(op,d[A],d[B],d[C]);
        if (m==LGP) reg[i<REGS ? i : d[DEST]]=i;
        else p->out[i]=i;
    }
    if (m==LGP) compact(p,REGS+INSTRUCTIONS-1);
    else p->count=EXPRESSIONS;
}

static void karva(Genome *g) {
    Program *p=&g->p;
    int child[KARVA], nodes=1;
    for (int i=0; i<nodes; ++i) {
        child[i]=nodes;
        nodes+=arity(g->gene[WIDTH*i+CODE]);
    }
    p->n=nodes;
    p->count=1;
    p->out[0]=nodes-1;
    for (int i=nodes-1; i>=0; --i) {
        const uint16_t *d=g->gene+i*WIDTH;
        int a=nodes-1-child[i];
        p->node[nodes-1-i]=d[CODE]<=CONST ? terminal(d) : operation(d[CODE],a,a-1,a-2);
    }
}

static void cartesian(Genome *g, int m) {
    Program *p=&g->p;
    int address[GRID];
    for (int i=0; i<GRID; ++i) {
        const uint16_t *d=g->gene+i*WIDTH;
        if (d[CODE]==WIRE) {
            address[i]=address[neighbor(i,d[A])];
            continue;
        }
        address[i]=p->n;
        Node *x=&p->node[p->n++];
        if (d[CODE]<=CONST) {
            *x=terminal(d);
        } else {
            int src[3]={0};
            for (int j=0; j<arity(d[CODE]); ++j) {
                int ref=d[A+j];
                src[j]=m==PDGP ? address[neighbor(i,ref)] : m==SMCGP ? i-1-ref : ref;
            }
            *x=operation(d[CODE],src[0],src[1],src[2]);
        }
    }
    if (m==SMCGP) {
        p->out[0]=GRID-1;
        p->count=1;
    } else {
        compact(p,address[GRID-1]);
    }
}

void graph_step(Program *p, const Genome *g, const double *values, int step) {
    for (int i=0; i<MODIFIERS; ++i) {
        const uint16_t *d=g->gene+(GRID+i)*WIDTH;
        if (step%d[C]) continue;
        int target=GRID-1-i;
        Node *x=&p->node[target];
        uint8_t source=target-d[values[d[CODE]]>0 ? A : B];
        switch (d[DEST]%arity(x->op)) {
            case 0: x->a=source; break;
            case 1: x->b=source; break;
            case 2: x->c=source; break;
        }
    }
}

static void swap_top(int *s, int n) {
    if (n<2) return;
    int tmp=s[n-2];
    s[n-2]=s[n-1];
    s[n-1]=tmp;
}

static bool push(Genome *g) {
    Program *p=&g->p;
    int real[PUSH_LEN], bit[PUSH_LEN], code[PUSH_LEN], exec[PUSH_LEN];
    int nr=0, nb=0, nc=0, ne=PUSH_LEN;
    for (int i=0; i<ne; ++i) exec[i]=ne-1-i;
    while (ne) {
        const uint16_t *d=g->gene+WIDTH*exec[--ne];
        int op=d[CODE];
        switch (op) {
            case QUOTE: if (ne) code[nc++]=exec[--ne]; continue;
            case DO_CODE: if (nc) exec[ne++]=code[--nc]; continue;
            case EXEC_SWAP: swap_top(exec,ne); continue;
            case DUP: if (nr) { real[nr]=real[nr-1]; ++nr; } continue;
            case BOOL_DUP: if (nb) { bit[nb]=bit[nb-1]; ++nb; } continue;
            case SWAP: swap_top(real,nr); continue;
            case BOOL_SWAP: swap_top(bit,nb); continue;
            case POP: if (nr) --nr; continue;
            case BOOL_POP: if (nb) --nb; continue;
            case TO_REAL: if (nb) real[nr++]=bit[--nb]; continue;
            case INPUT: case CONST:
                real[nr++]=p->n;
                p->node[p->n++]=terminal(d);
                continue;
        }
        int a=0,b=0,c=0;
        if (op==IF) {
            if (!nb || nr<2) continue;
            a=bit[--nb];
            c=real[--nr];
            b=real[--nr];
        } else {
            bool logical=op==AND || op==OR || op==NOT;
            int *s=logical ? bit : real;
            int *depth=logical ? &nb : &nr;
            if (*depth<arity(op)) continue;
            if (arity(op)==2) b=s[--*depth];
            a=s[--*depth];
        }
        if (op>=LT && op<=NOT) bit[nb++]=p->n;
        else real[nr++]=p->n;
        p->node[p->n++]=operation(op,a,b,c);
    }
    if (!nr) return false;
    compact(p,real[nr-1]);
    return true;
}

bool graph_make(Genome *g, int method, int features, Rng *r,
                const Genome *mother, const Genome *father) {
    int n=length(method);
    if (!n || features<1 || features>256 || (!!mother!=!!father)) return false;
    memset(g,0,sizeof *g);
    g->len=n*WIDTH;
    if (mother) {
        if (mother->len!=g->len || father->len!=g->len) return false;
        memcpy(g->gene,mother->gene,g->len*sizeof *g->gene);
        vary(g,method,features,r,father);
    } else {
        for (int i=0; i<n; ++i) random_gene(g->gene+i*WIDTH,method,i,features,r);
    }
    switch (method) {
        case MEP: case LGP: linear(g,method); break;
        case GEP: karva(g); break;
        case CGP: case PDGP: case SMCGP: cartesian(g,method); break;
        case PUSH: return push(g);
        default: return false;
    }
    return true;
}
