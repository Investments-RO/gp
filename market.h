#ifndef MARKET_H
#define MARKET_H
#include "gp.h"
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <time.h>

enum { DAYS=520, NFEATURES=32, MAXROWS=25*DAYS, REGIMES=6 };
typedef struct {
    uint32_t day, minute;
    double bid,ask,next_bid,next_ask,f[NFEATURES];
} Bar;
_Static_assert(sizeof(Bar)==296, "market row");
typedef struct {
    int days, n;
    uint32_t date[DAYS];
    int end[DAYS];
    uint8_t regime[DAYS];
    int sessions[REGIMES];
    bool month_end[DAYS];
    Bar data[MAXROWS];
} Market;
typedef struct {
    double net,dd,sharpe,worst,cost;
    int trades,active,size;
    double gains,losses;
    int meaningful;
} Score;
typedef struct { Score r[REGIMES]; } Conditional;
typedef struct {
    double ret[DAYS];
} Series;
void fail(const char *msg);
void load(Market *m, char part);
double cpu(void);
bool valid(const Program *p,int features);
void simulate(const Market *m,const Genome *g,int method,int count,Score *scores,Series *series,double cost,Conditional *conditions);
int live_size(const Program *p,int root);
double latency(const Market *m,const Genome *g,int method);
#endif
