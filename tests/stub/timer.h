struct stopwatch{int n;};
static inline void stopwatch_init_msecs_expire(struct stopwatch*s,int m){s->n=100000;}
static inline int stopwatch_expired(struct stopwatch*s){return --s->n<0;}
