#include "gp.h"

enum { CODONS = 4 * LIMIT, META_MAX = 6 };
_Static_assert((int)GENES >= (int)CODONS, "Insufficient codon storage");

typedef struct {
    Rng *r;
    int inputs;
    Genome *mapping;
} Grammar;

static int draw(Grammar *s, int n) {
    if (s->mapping) {
        int i = s->mapping->len++;
        return s->mapping->gene[i] % n;
    }
    return (int)rnd(s->r, n);
}

static int emit(Program *p, Node x) {
    if (p->n >= LIMIT) return -1;
    int i = p->n++;
    p->node[i] = x;
    return i;
}

static bool logical(int op) {
    return op >= LT && op <= NOT;
}

static bool expects_bool(int op, int slot) {
    return op == AND || op == OR || op == NOT || (op == IF && slot == 0);
}

static Node terminal(Grammar *s) {
    int v = draw(s, 5 * s->inputs);
    if (v < 4 * s->inputs) return (Node){.op = INPUT, .a = v % s->inputs};
    return (Node){.op = CONST, .k = (draw(s, 401) - 200) / 100.f};
}

static int numeric_op(Grammar *s) {
    static const uint8_t ops[] = {ADD,SUB,MUL,DIV,MIN,MAX,NEG,ABS,TANH,LOGABS,IF,LAG,EMA};
    return ops[draw(s, sizeof ops / sizeof *ops)];
}

static int derive(Program *p, Grammar *s, int depth, bool typed, bool boolean, bool force) {
    if (p->n >= LIMIT || (s->mapping && s->mapping->len > CODONS - 3)) return -1;
    if (!boolean && (depth <= 0 || (!force && draw(s, 100) < 38)))
        return emit(p, terminal(s));
    int op = boolean ? LT + draw(s, depth <= 1 ? 2 : 5)
        : typed ? numeric_op(s) : ADD + draw(s, OPS - ADD);
    uint8_t arg[3] = {0};
    for (int k = 0; k < arity(op); ++k) {
        int j = derive(p, s, depth - 1, typed, typed && expects_bool(op, k), false);
        if (j < 0) return -1;
        arg[k] = j;
    }
    return emit(p, (Node){op,arg[0],arg[1],arg[2],0});
}

static int graft(Program *p, const Program *host, int i, int cut, const Program *donor, int root) {
    if (i == cut) return graft(p, donor, root, -1, NULL, -1);
    Node x = host->node[i];
    uint8_t *arg[] = {&x.a,&x.b,&x.c};
    for (int k = 0; k < arity(x.op); ++k) {
        int j = graft(p, host, *arg[k], cut, donor, root);
        if (j < 0) return -1;
        *arg[k] = j;
    }
    return emit(p, x);
}

static int point(const Program *p, Rng *r, bool typed, bool boolean) {
    if (!typed) return (int)rnd(r, p->n);
    int id[LIMIT], n = 0;
    for (int i = 0; i < p->n; ++i)
        if (logical(p->node[i].op) == boolean) id[n++] = i;
    return n ? id[rnd(r, n)] : -1;
}

static int vary(Program *p, Grammar *s, const Program *a, const Program *b, bool typed) {
    int i = (int)rnd(s->r, a->n);
    bool boolean = typed && logical(a->node[i].op);
    int j = rnd(s->r, 100) < 65 ? point(b, s->r, typed, boolean) : -1;
    Program mutation = {.n = 0};
    if (j < 0) {
        if (i==a->n-1) return -1;
        j = derive(&mutation, s, 1 + rnd(s->r, 4), typed, boolean, false);
        if (j < 0) return -1;
        b = &mutation;
    }
    return graft(p, a, a->n - 1, i, b, j);
}

static int grammatical(Genome *g, Grammar *s, const Genome *a, const Genome *b) {
    if (!a) {
        for (int i = 0; i < CODONS; ++i) g->gene[i] = rnd(s->r, 65536);
    } else {
        int cut = rnd(s->r, 100) < 65 ? (int)rnd(s->r, a->len) : CODONS;
        for (int i = 0; i < CODONS; ++i) g->gene[i] = (i < cut ? a : b)->gene[i];
        if (cut == CODONS || rnd(s->r, 4) == 0) {
            int locus = rnd(s->r, a->len);
            g->gene[locus] = rnd(s->r, 65536);
        }
    }
    s->mapping = g;
    return derive(&g->p, s, 12, true, false, true);
}

static int adjoining(Program *p, Grammar *s, const Program *a, const Program *b) {
    if (rnd(s->r, 4) == 0) return vary(p, s, a, b, true);
    int site = rnd(s->r, a->n);
    bool boolean = logical(a->node[site].op);
    Program aux = {.n = 0};
    int root, foot;
    int donor = point(b, s->r, true, boolean);
    if (donor >= 0 && arity(b->node[donor].op) && rnd(s->r, 2)) {
        int holes[LIMIT], n = 0;
        int begin = donor;
        while (arity(b->node[begin].op)) begin = b->node[begin].a;
        for (int j = begin; j < donor; ++j)
            if (logical(b->node[j].op) == boolean) holes[n++] = j;
        if (n) {
            foot = holes[rnd(s->r, n)];
            root = graft(&aux, b, donor, foot, a, site);
            return root < 0 ? -1 : graft(p, a, a->n - 1, site, &aux, root);
        }
    }
    int op = boolean ? AND + draw(s, 3) : numeric_op(s);
    int first = op == IF ? 1 : 0;
    foot = first + draw(s, arity(op) - first);
    uint8_t arg[3] = {0};
    for (int k = 0; k < arity(op); ++k) {
        int j = k == foot ? graft(&aux, a, site, -1, NULL, -1)
            : derive(&aux, s, 2, true, expects_bool(op, k), false);
        if (j < 0) return -1;
        arg[k] = j;
    }
    root = emit(&aux, (Node){op,arg[0],arg[1],arg[2],0});
    return root < 0 ? -1 : graft(p, a, a->n - 1, site, &aux, root);
}

static int append_dag(Program *p, const Program *source) {
    int base = p->n;
    if (base + source->n > LIMIT) return -1;
    for (int i = 0; i < source->n; ++i) {
        Node x = source->node[i];
        int count = arity(x.op);
        if (count > 0) x.a += base;
        if (count > 1) x.b += base;
        if (count > 2) x.c += base;
        p->node[p->n++] = x;
    }
    return p->n - 1;
}

static int semantic(Program *p, Grammar *s, const Program *a, const Program *b) {
    int left = append_dag(p, a);
    int t = derive(p, s, 2, false, false, false);
    if (left < 0 || t < 0) return -1;
    if (rnd(s->r, 100) < 65) {
        int right = append_dag(p, b);
        if (right < 0 || p->n + 9 > LIMIT) return -1;
        int one = emit(p, (Node){.op = CONST, .k = 1});
        int half = emit(p, (Node){.op = CONST, .k = .5f});
        int y = emit(p, (Node){.op = TANH, .a = t});
        int z = emit(p, (Node){.op = ADD, .a = y, .b = one});
        int w = emit(p, (Node){.op = MUL, .a = z, .b = half});
        int inv = emit(p, (Node){.op = SUB, .a = one, .b = w});
        int l = emit(p, (Node){.op = MUL, .a = w, .b = left});
        int r = emit(p, (Node){.op = MUL, .a = inv, .b = right});
        return emit(p, (Node){.op = ADD, .a = l, .b = r});
    }
    int u = derive(p, s, 2, false, false, false);
    if (u < 0 || p->n + 6 > LIMIT) return -1;
    int y = emit(p, (Node){.op = TANH, .a = t});
    int z = emit(p, (Node){.op = TANH, .a = u});
    int d = emit(p, (Node){.op = SUB, .a = y, .b = z});
    int half_step = emit(p, (Node){.op = CONST, .k = .05f});
    int delta = emit(p, (Node){.op = MUL, .a = d, .b = half_step});
    return emit(p, (Node){.op = ADD, .a = left, .b = delta});
}

static void breed_operator(Genome *g, Grammar *s, const Genome *a, const Genome *b) {
    if (!a) {
        g->len = 1 + draw(s, 3);
        for (int i = 0; i < g->len; ++i) g->gene[i] = draw(s, 65536);
        return;
    }
    int prefix = draw(s, a->len + 1);
    int suffix = draw(s, b->len);
    for (int i = 0; i < prefix; ++i) g->gene[g->len++] = a->gene[i];
    for (int i = suffix; i < b->len && g->len < META_MAX; ++i) g->gene[g->len++] = b->gene[i];
    int action = draw(s, 10);
    int locus = draw(s, g->len);
    if (action == 0 && g->len > 1) {
        --g->len;
        memmove(g->gene + locus, g->gene + locus + 1, (g->len - locus) * sizeof *g->gene);
    } else if (action == 1 && g->len < META_MAX) {
        g->gene[g->len++] = draw(s, 65536);
    } else if (action < 5) {
        g->gene[locus] ^= 1u << draw(s, 16);
    }
}

static int target(const Program *p, Grammar *s, int mode) {
    if (!mode) return p->n - 1;
    if (mode == 1) return draw(s, p->n);
    int sites[LIMIT], n = 0;
    for (int i = 0; i < p->n; ++i)
        if ((arity(p->node[i].op) == 0) == (mode == 2)) sites[n++] = i;
    return n ? sites[draw(s, n)] : p->n - 1;
}

static int transform(Program *p, Grammar *s, const Program *a, const Program *b, uint16_t word) {
    int site = target(a, s, (word >> 3) & 3);
    int op = word & 7;
    Node old = a->node[site];
    if (op == 0 && arity(old.op)) {
        uint8_t child[] = {old.a,old.b,old.c};
        return graft(p, a, a->n - 1, site, a, child[(word >> 8) % arity(old.op)]);
    }
    Program part = {.n = 0};
    int root;
    if (op == 1 || op == 2) {
        int u = graft(&part, a, site, -1, NULL, -1);
        if (u < 0) return -1;
        static const uint8_t unary[] = {NEG,ABS,TANH,LOGABS,NOT,LAG,EMA};
        root = emit(&part, (Node){.op = unary[(word >> 8) % (sizeof unary / sizeof *unary)], .a = u});
    } else {
        int from = (word >> 5) & 3;
        if (from < 2) {
            const Program *donor = from ? a : b;
            int j = target(donor, s, (word >> 7) & 3);
            root = graft(&part, donor, j, -1, NULL, -1);
        } else {
            if (site==a->n-1 && op<5) return -1;
            root = derive(&part, s, 1 + ((word >> 7) & 3), false, false, from == 2);
        }
        if (root < 0) return -1;
        if (op >= 5) {
            int left = graft(&part, a, site, -1, NULL, -1);
            if (left < 0) return -1;
            static const uint8_t binary[] = {ADD,SUB,MUL,DIV,MIN,MAX,LT,GT,AND,OR};
            int fn = binary[(word >> 9) % (sizeof binary / sizeof *binary)];
            root = emit(&part, (Node){.op = fn, .a = root, .b = left});
        }
    }
    return root < 0 ? -1 : graft(p, a, a->n - 1, site, &part, root);
}

static int meta(Genome *g, Grammar *s, const Program *a, const Program *b) {
    Program buffer;
    int root = -1;
    for (int i = 0; i < g->len; ++i) {
        Program *p = (g->len - i) % 2 ? &g->p : &buffer;
        p->n = 0;
        root = transform(p, s, a, b, g->gene[i]);
        if (root < 0) return -1;
        a = p;
    }
    return root;
}

bool tree_make(Genome *g, int method, int features, Rng *r, const Genome *mother, const Genome *father) {
    Grammar s = {.r = r, .inputs = features};
    if (features < 1 || features > 256 || !!mother != !!father) return false;
    if (method != TREE && method != STGP && method != GE && method != TAG3P &&
        method != GSGP && method != META) return false;
    g->p.n = g->p.count = g->len = g->chosen = 0;
    int root;
    if (method == META) breed_operator(g, &s, mother, father);
    if (method == GE) {
        root = grammatical(g, &s, mother, father);
    } else if (!mother) {
        int depth = 2 + draw(&s, 4);
        root = derive(&g->p, &s, depth, method == STGP || method == TAG3P, false, true);
    } else {
        const Program *a = &mother->p, *b = &father->p;
        switch (method) {
            case TREE:
            case STGP: root = vary(&g->p, &s, a, b, method == STGP); break;
            case TAG3P: root = adjoining(&g->p, &s, a, b); break;
            case GSGP: root = semantic(&g->p, &s, a, b); break;
            case META: root = meta(g, &s, a, b); break;
            default: return false;
        }
    }
    if (root < 0 || root != g->p.n - 1) return false;
    g->p.out[0] = root;
    g->p.count = 1;
    return true;
}
