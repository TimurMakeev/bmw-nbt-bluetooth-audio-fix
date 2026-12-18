#ifndef MULTIPLE_H
#define MULTIPLE_H
#include "route.h"
#define QUIET_MS 2000UL
/* A new request is allowed only after the entire triple returned to idle.
 * After a request, a quick reopen stays in the same episode. Never resend
 * on a timer, never reinterpret HFP loss as an intentional user choice. */
typedef struct {
    unsigned long quiet_since;
    unsigned requests;
    int quiet, skip, announced;
} Watch;
static int next_action(Watch *w, Route *r, unsigned long now,
                       uint32_t type, uint32_t id, const void *buf, unsigned n) {
    int proposed, was_idle;
    if(r->blocked) return OBSERVE;
    was_idle=r->idle_seen && idle(r);
    r->finished=0;
    proposed=feed(r,type,id,buf,n);
    if(r->blocked || !r->idle_seen) return OBSERVE;
    if(idle(r)) {
        if(!w->quiet) {
            w->quiet_since=now;
            w->quiet=1;
            w->skip=0;
            r->finished=r->seen_live=r->sent=r->matched=0;
        }
        return OBSERVE;
    }
    if(was_idle) {
        if(w->quiet && w->requests && now-w->quiet_since<QUIET_MS) w->skip=1;
        w->quiet=0;
    }
    if(w->skip || proposed!=IPHONE || r->desired!=IPHONE) return OBSERVE;
    w->requests++;
    return IPHONE;
}
#endif
