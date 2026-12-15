#ifndef STUDY_GP_H
#define STUDY_GP_H
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <math.h>

enum Method {TREE, STGP, LGP, MEP, GEP, CGP, PDGP, GE, TAG3P, PUSH, GSGP, META, SMCGP, METHODS};
enum Op {INPUT, CONST, ADD, SUB, MUL, DIV, MIN, MAX, NEG, ABS, TANH, LOGABS, LT, GT, AND, OR, NOT, IF, LAG, EMA, OPS};
enum {LIMIT=128, GENES=1024, OUTPUTS=32};
typedef struct { uint8_t op,a,b,c; float k; } Node;
typedef struct { int n,count; Node node[LIMIT]; uint8_t out[OUTPUTS]; } Program;
typedef struct { Program p; uint16_t gene[GENES]; int len; int chosen; } Genome;
typedef struct { uint64_t s; } Rng;
static inline uint32_t rnd(Rng *r, uint32_t n) {
    uint64_t x=r->s;
    x^=x>>12; x^=x<<25; x^=x>>27; r->s=x;
    return (uint32_t)((((x*UINT64_C(2685821657736338717))>>32)*n)>>32);
}
static inline float constant(Rng *r) { return ((int)rnd(r,401)-200)/100.f; }
static inline int arity(int op) {
    if (op<=CONST) return 0;
    if (op==IF) return 3;
    if ((op>=NEG && op<=LOGABS) || op==NOT || op>=LAG) return 1;
    return 2;
}
bool tree_make(Genome *g, int method, int features, Rng *r, const Genome *mother, const Genome *father);
bool graph_make(Genome *g, int method, int features, Rng *r, const Genome *mother, const Genome *father);
void graph_step(Program *p, const Genome *g, const double *values, int step);
#endif
