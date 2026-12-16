#!/usr/bin/env python3
"""A stand-in for zfs, for the replication test: datasets in a JSON file ($ZSTATE). What counts is copied from OpenZFS (dmu_recv.c):
a received snapshot keeps its sender's clock time, and receive -F destroys every snapshot newer than the common one."""
import sys,os,json,time,random
a=sys.argv[1:];F=os.environ["ZSTATE"]
def load():
    try: return json.load(open(F))
    except OSError: return {"txg":0,"ds":{}}
S=load()
def save(): json.dump(S,open(F+".t","w")); os.replace(F+".t",F)
def die(m,c=1): print(m,file=sys.stderr); sys.exit(c)
now=int(time.time())+int(os.environ.get("CLOCK_OFF","0") or 0)
if a[0]!="list" and a[0]!="get": open(F+".log","a").write(" ".join(a)+"\n")
def split(n):
    for c in "@#":
        if c in n: return n.split(c,1)[0],c,n.split(c,1)[1]
    return n,"",""
if a[0]=="list":
    t="fs"; srt=None; o="name"; H=0; pos=[]; i=1
    while i<len(a):
        if a[i]=="-t": t=a[i+1]; i+=2
        elif a[i]=="-s": srt=a[i+1]; i+=2
        elif a[i] in("-o",): o=a[i+1]; i+=2
        elif a[i]=="-d": i+=2
        elif a[i].startswith("-"): i+=1
        else: pos.append(a[i]); i+=1
    d,c,n=split(pos[0])
    if d not in S["ds"]: die(f"cannot open '{d}': dataset does not exist")
    if c:
        L=S["ds"][d]["snaps" if c=="@" else "marks"]
        if not any(x["n"]==n for x in L): die("dataset does not exist")
        print(pos[0]); sys.exit()
    if t=="fs": print(d); sys.exit()
    L=S["ds"][d]["snaps" if t=="snapshot" else "marks"]; 
    if srt: L=sorted(L,key=lambda x:(x["creation" if srt=="creation" else "txg"]))
    for x in L: print(d+("@" if t=="snapshot" else "#")+x["n"]+("\t%d"%x["creation"] if "creation" in o else ""))
elif a[0]=="snapshot":
    d,_,n=split(a[-1]); S["txg"]+=1
    if os.environ.get("POOLFULL"): die("cannot create snapshot: out of space")
    S["ds"].setdefault(d,{"snaps":[],"marks":[],"written":0})["snaps"].append({"n":n,"creation":now,"txg":S["txg"],"guid":random.getrandbits(63),"holds":[]}); save()
elif a[0]=="bookmark":
    d,_,n=split(a[1]); _,_,m=split(a[2]); x=[s for s in S["ds"][d]["snaps"] if s["n"]==n][0]; S["ds"][d]["marks"].append({**x,"n":m}); save()
elif a[0] in("hold","release"):
    d,_,n=split(a[2]); x=[s for s in S["ds"][d]["snaps"] if s["n"]==n]
    if not x: die("no such")
    h=x[0]["holds"]
    if a[0]=="hold": h.append(a[1])
    elif a[1] in h: h.remove(a[1])
    else: die("no such tag")
    save()
elif a[0]=="holds":
    d,_,n=split(a[-1])
    for s in S["ds"][d]["snaps"]:
        if s["n"]==n:
            for h in s["holds"]: print(a[-1],h,"x",sep="\t")
elif a[0]=="destroy":
    d,c,n=split(a[-1]); k="snaps" if c=="@" else "marks"; x=[s for s in S["ds"][d][k] if s["n"]==n]
    if not x or x[0]["holds"] and k=="snaps": die("dataset is busy")
    L=S["ds"][d][k]
    if c=="@":   # destroying the newest snapshot: what it held counts as written since the one before
        L2=sorted(L,key=lambda s:s["txg"])
        if L2[-1] is x[0]: S["ds"][d]["written"]=1
    L.remove(x[0]); save()
elif a[0]=="get":
    p=a[-2]; d=split(a[-1])[0]
    if d not in S["ds"]: die("does not exist")
    print({"receive_resume_token":"-","encryption":"off","written":S["ds"][d]["written"]}.get(p,"-"))
elif a[0]=="send":
    d,_,n=split(a[-1]); x=[s for s in S["ds"][d]["snaps"] if s["n"]==n][0]; fr=0
    if "-i" in a:
        fd,c,fnm=split(a[a.index("-i")+1]); fr=[s for s in S["ds"][fd]["snaps" if c=="@" else "marks"] if s["n"]==fnm][0]["guid"]
    print(json.dumps({**x,"holds":[],"from":fr}))
elif a[0]=="receive":
    raw=sys.stdin.read()
    if not raw: die("cannot receive: failed to read from stream")
    x=json.loads(raw); fr=x.pop("from"); d=a[-1]; force="-F" in a
    if fr==0:
        if d in S["ds"]: die("destination exists")
        S["ds"][d]={"snaps":[],"marks":[],"written":0}
    else:   # OpenZFS dmu_recv.c recv_begin_check_existing_impl / dmu_recv_end_sync
        L=sorted(S["ds"][d]["snaps"],key=lambda s:s["txg"]); ix=[i for i,s in enumerate(L) if s["guid"]==fr]
        if not ix: die("most recent snapshot does not match incremental source")
        if not force and (ix[0]!=len(L)-1 or S["ds"][d]["written"]): die("destination has been modified since most recent snapshot")
        for s in L[ix[0]+1:]:
            if s["holds"]: die("busy")
            open(F+".log","a").write("  ROLLBACK DESTROYED "+s["n"]+"\n")
        S["ds"][d]["snaps"]=L[:ix[0]+1]
    S["txg"]+=1; x["txg"]=S["txg"]; S["ds"][d]["snaps"].append(x); S["ds"][d]["written"]=0; save()
elif a[0]=="set": pass
