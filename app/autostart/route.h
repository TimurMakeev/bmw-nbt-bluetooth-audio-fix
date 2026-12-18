/* QNX 6.5 x86, NBT 017, primary Bluephone. No callbacks for media, dialing or call control. */
#ifndef ROUTE017_H
#define ROUTE017_H
#include <stdint.h>
#include <string.h>
#define SG_AUDIO 0xc0000000u
#define SG_CALLS 0xc0000002u
#define SG_HF 0xc0000006u
#define SET_HF 0x2bu
#define RESULT_HF 0x80000035u
enum { OBSERVE=-1, IPHONE=0, BMW=1 };
typedef struct {
    int desired, audio, hf, calls, idle_seen, sent, blocked, matched, seen_live, finished;
} Route;
static void init_route(Route *r, int choice) {
    memset(r,0,sizeof *r);
    r->desired=choice;
    r->audio=r->hf=r->calls=-1;
    if(choice!=OBSERVE && choice!=BMW && choice!=IPHONE) r->blocked=1;
}
static int idle(const Route *r) { return !r->audio && !r->hf && !r->calls; }
static int live_bmw(const Route *r) { return r->audio==1 && r->hf==1 && r->calls==1; }
/* NBT 017 CallList starts with eight slot IDs followed by eight line
   states (both vectors prefixed by their length). Never decode names/numbers. */
static int count_lines(const void *buf,unsigned len) {
    uint32_t v[18];
    int i,active=0;
    if(!buf || len<460 || len>65536) return -1;
    memcpy(v,buf,sizeof v);
    if(v[0]!=8 || v[9]!=8) return -1;
    for(i=10;i<18;i++) {
        if(v[i]>7) return -1;
        if(v[i]) ++active;
    }
    return active;
}
/* Return proposed one-word request only after three independent reports.
   A session is intentionally limited to the first transition out of a verified idle.
   Neither a spontaneous disconnect nor end of call changes desired. */
static int feed(Route *r, uint32_t type, uint32_t id, const void *buf, unsigned len) {
    uint32_t v=0;
    if (r->blocked || r->finished) return OBSERVE;
    if (id==SET_HF && (type==0x204 || type==0x205)) { r->blocked=1; return OBSERVE; }
    if (id!=SG_AUDIO && id!=SG_HF && id!=SG_CALLS) return OBSERVE;
    if (type!=0x202 || !buf ||
        (id!=SG_CALLS && len!=12)) {
        r->blocked=1; return OBSERVE;
    }
    if(id==SG_CALLS) v=(uint32_t)count_lines(buf,len);
    else memcpy(&v,buf,sizeof v);
    if(v>1) {r->blocked=1; return OBSERVE;}
    if(id==SG_AUDIO) r->audio=(int)v;
    if(id==SG_HF) r->hf=(int)v;
    if(id==SG_CALLS) r->calls=(int)v;
    if(!r->idle_seen) {
        if(idle(r)) r->idle_seen=1;
        return OBSERVE;
    }
    if(r->calls==1) r->seen_live=1;
    if(r->seen_live && !r->calls) r->finished=1;
    if(r->sent && r->calls==1 && r->hf==r->desired && r->audio==r->desired)
        r->matched=1;
    if(r->desired==OBSERVE || r->sent || r->finished || r->calls!=1) return OBSERVE;
    if(r->desired==IPHONE && live_bmw(r)) {
        r->sent=1; return IPHONE;
    }
    /* A new call list can precede SCO. Never force ON during setup.
       BMW keeps stock routing and checks that handsfree actually came on. */
    if(r->desired==BMW && live_bmw(r)) r->matched=1;
    return OBSERVE;
}
#endif
