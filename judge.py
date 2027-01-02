#!/usr/bin/env python3
"""Phase two. Reads only docs/facts and rules.json. Standard library only.
judge.py colors          write docs/colors.json, print a checkup for the reviewer
judge.py page [REVIEW]   check REVIEW (JSON) if given, then write docs/index.html"""
import hashlib,sys,re,csv,json,html,pathlib
from datetime import datetime,timedelta
G,Y,R="green","yellow","red"; RANK={G:0,Y:1,R:2}; NAME=[G,Y,R]
ROOT=pathlib.Path(__file__).resolve().parent; FACTS=ROOT/"docs/facts"; OUT=ROOT/"docs"; LOG=ROOT/"log"
def worst(cs): return NAME[max((RANK[c] for c in cs),default=1)]
def band(v,l):
    """At or under green_max is green, at or over red_min is red. Missing is never green."""
    if v is None: return Y
    return G if v<=l["green_max"] else R if v>=l["red_min"] else Y
def nums(s): return [int(x) for x in re.findall(r"\d+",s or "")]
def lifts(resort,core):
    """Status per core lift: open, closed or unknown. A lift scheduled to open counts as open."""
    st={c:"unknown" for c in core}
    for k,v in resort.items():
        m=re.match(r"RESORT-LIFTS-(.+)",k)
        if not m: continue
        for n in v.split(", "):
            if n in st: st[n]="open" if re.match(r"OPEN|SCHEDULED",m[1]) else "closed"
    return st
def score_hour(h,ctx,rules):
    """h: wind, gust, clouds, precip, liquid24, time. ctx: base, lifts, new_snow, alerts, first_day."""
    L=rules["limits"]; why=[]; c={}
    for k in("wind","clouds","precip"): c[k]=band(h[k],L[k])
    # NWS leaves gusts blank when they are close to the wind speed.
    c["gusts"]=band(h["gust"] if h["gust"] is not None else h["wind"],L["gusts"])
    for k in("wind","gusts","clouds","precip"):
        if c[k]!=G: v=h["gust"] if k=="gusts" and h["gust"] is not None else h["wind"] if k=="gusts" else h[k]; why.append((c[k],f"{L[k]['label'].lower()} unknown" if v is None else {"wind":f"wind {v} mph","gusts":f"gusts {v} mph","clouds":("gray, " if c[k]==R else "")+f"{v}% cloud","precip":f"{v}% chance of snow or rain"}[k]))
    b=ctx["base"]; q=rules["base_inches"]; c["base"]=Y if b is None else G if b>=q["green_min"] else R if b<q["red_below"] else Y
    if c["base"]!=G: why.append((c["base"],"base depth unknown" if b is None else f"base {b} inches"))
    if ctx["first_day"]:
        s=list(ctx["lifts"].values()); c["lifts"]=G if all(x=="open" for x in s) else R if all(x=="closed" for x in s) else Y
        if c["lifts"]!=G: why.append((c["lifts"],"; ".join(f"{n} {x}" for n,x in ctx["lifts"].items() if x!="open")))
    t=worst(c.values()); B=rules["blowing_snow"]; g=h["gust"] or 0
    fresh=(h["liquid24"] or 0)>=B["liquid_inches_past_24h"] or (ctx["first_day"] and (ctx["new_snow"] or 0)>=B["new_snow_inches"])
    if fresh and g>=B["gust_mph"] and t!=R: t=NAME[RANK[t]+1]; why.append((t,"fresh snow blowing around"))
    for a in ctx["alerts"]:
        if a["name"] in rules["red_alerts"]:
            s,e=(datetime.fromisoformat(a[x]).replace(tzinfo=None) if a[x] else None for x in("start","end"))
            if (s is None or h["time"]>=s-timedelta(minutes=59)) and (e is None or h["time"]<e): t=R; why.append((R,a["name"].lower())); c["alert"]=R; break
    return t,c,list(dict.fromkeys(w for k,w in sorted(why,key=lambda x:-RANK[x[0]]) if k==t))
def active(alerts,names,t):
    """First alert in names that covers the hour starting at t. An alert with no times always counts."""
    for a in alerts:
        s,e=(datetime.fromisoformat(a[k]).replace(tzinfo=None) if a[k] else None for k in("start","end"))
        if a["name"] in names and (s is None or t>=s-timedelta(minutes=59)) and (e is None or t<e): return a["name"]
def bounded(alerts,now):
    """An alert with no times at all would color the whole week. Count it only through tomorrow."""
    end=(now.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=2)).isoformat(); return [{**a,"end":end} if not a["start"] and not a["end"] else a for a in alerts]
def score_drive(h,alerts,rules):
    """h: temp, wind, gust, precip, liquid, wet, weather, time. wet: inches in the past hours, None if not known."""
    c={}; why=[]; t=h["temp"]; W=rules.get("wet_road"); I=rules.get("ice_temp"); S=rules["snow"]; L=rules["limits"]; p=h["precip"]
    def put(k,col,msg=""):
        if k not in c or RANK[col]>RANK[c[k]]: c[k]=col
        if col!=G: why.append((col,msg))
    put("snow",G)
    if I: put("ice",G)
    if not I: pass
    elif t is None: put("ice",Y,"temperature unknown")
    elif h.get("frozen") and (h["wet"] is None or h["wet"]<W["liquid_inches"]):
        put("ice",R if t<=I["red_max"] else Y,f"ice {'likely' if t<=I['red_max'] else 'possible'}, no thaw since the storm")
    elif h["wet"] is None:
        if t<=I["yellow_max"]: put("ice",Y,"near freezing, recent rain unknown")
    elif h["wet"]>=W["liquid_inches"]:
        if t<=I["red_max"]: put("ice",R,f"ice likely, wet roads at {t}°F")
        elif t<=I["yellow_max"]: put("ice",Y,f"ice possible, wet roads at {t}°F")
    if p is None: put("snow",Y,"chance of rain or snow unknown")
    else:
        if re.search(r"freezing|sleet|ice pellets",h["weather"]): put("ice" if I else "snow",R if p>=S["likely_percent"] else Y,"freezing rain or sleet")
        if "snow" in h["weather"] and p>=S["likely_percent"]: put("snow",R if t is not None and t<=S["red_max_temp"] else Y,"snow likely" if t is not None and t<=S["red_max_temp"] else "snow in the mix")
        elif "snow" in h["weather"] and p>=S.get("cold_chance_percent",101) and t is not None and t<=S["red_max_temp"]: put("snow",Y,"chance of snow below freezing")
    if h["liquid"] is None: put("rain",Y,"rain amount unknown")
    else: put("rain",Y if h["liquid"]>=rules["heavy_rain_inches_per_hour"] and c["snow"]==G else G,"steady rain")
    for k,v in(("wind",h["wind"]),("gusts",h["gust"] if h["gust"] is not None else h["wind"])):
        q=L[k]; put(k,Y if v is None else R if v>=q["red_min"] else Y if v>=q["yellow_min"] else G,f"{k} unknown" if v is None else f"{k} {v} mph")
    for names,col in((rules["red_alerts"],R),(rules["yellow_alerts"],Y)):
        n=active(alerts,names,h["time"])
        if n: put("alert",col,n.lower())
    k=worst(c.values()); return k,c,list(dict.fromkeys(w for q,w in why if q==k))
def score_pass(h,alerts,q):
    """One place, one hour, weather only. h: temp, wind, gust, precip, liquid, wet12, wet24, weather, time. None if the forecast has ended."""
    if h is None: return Y,{},[(Y,"forecast ends")]
    c={}; why=[]; t,p,l=h["temp"],h["precip"],h["liquid"]; D,S,I,L=q["dry"],q["snow"],q["ice"],q["limits"]; wx=h["weather"]
    def put(k,col,msg=""):
        if k not in c or RANK[col]>RANK[c[k]]: c[k]=col
        if col!=G: why.append((col,msg))
    for names,col in((q["red_alerts"],R),(q["yellow_alerts"],Y)):
        n=active(alerts,names,h["time"])
        if n: put("alert",col,n.lower())
    put("precip",G); put("ice",G); falling=(p or 0)>D["chance_max"] or (l or 0)>0; frozen="snow" in wx or (t is not None and t<=I["max_temp"])
    if t is None: put("ice",Y,"temperature unknown")
    if p is None or l is None: put("precip",Y,"rain or snow unknown")
    if falling: put("precip",Y,"rain or snow" if t is None else "flurries possible" if frozen else "rain possible" if (p or 0)<50 else "rain")
    if falling and frozen and (l or 0)>=S["heavy_inches_per_hour"]: put("precip",R,"heavy snow")
    elif falling and frozen and (t is None or t<=S["max_temp"]) and ((l or 0)>=S["red_inches_per_hour"] or (p or 0)>=S["red_percent"]): put("precip",R,"snow that could stick")
    if (l or 0)>=q["heavy_rain_inches_per_hour"]: put("precip",R,"heavy snow" if frozen else "heavy rain")
    if re.search(r"freezing (rain|drizzle)|sleet|ice pellets",wx): put("ice",R if p is None or p>D["chance_max"] else Y,"freezing rain or sleet")
    elif "freezing fog" in wx: put("ice",Y,"freezing fog")
    if "blowing snow" in wx: put("wind",Y,"blowing snow")
    a,b=h["wet12"],h["wet24"]
    if h.get("frozen") and (a is None or a<I["liquid_inches"]): put("ice",R,"ice likely, no thaw since the storm")
    elif a is None:
        if t is None or t<=D["cold_temp"]: put("ice",Y,"recent rain or snow unknown")
    elif a>=I["liquid_inches"] and t is not None and t<=I["max_temp"]: put("ice",R,"ice likely from recent snow or rain")
    elif a>=D["wet_inches"]: put("ice",Y,"road may still be wet")
    elif t is None or t<=D["cold_temp"]:
        if b is None: put("ice",Y,"recent rain or snow unknown")
        elif b>=D["wet_inches"]: put("ice",Y,"cold, and not yet dry for a full day")
    for k,v in(("wind",h["wind"]),("gusts",h["gust"] if h["gust"] is not None else h["wind"])):
        z=L[k]; put(k,Y if v is None else R if v>=z["red_min"] or (falling and v>=z["yellow_min"]) else Y if v>=z["yellow_min"] else G,f"{k} unknown" if v is None else f"{k} {v} mph"+(" with rain or snow" if falling and v<z["red_min"] else ""))
    return worst(c.values()),c,why
def chain_level(roads):
    """Color and words for I-80 as Caltrans reports it now. Anything not plainly clear is not green."""
    o=G,""
    for i,n in(("EB","eastbound"),("WB","westbound")):
        v=roads.get(f"ROAD-I80-{i}-CHAINS","Unknown"); lv=re.split(r"[:\s]",v)[0]
        k=(R,f"{lv} {n}") if lv in("R1","R2","R3","Held","Closed") else (G,"") if lv=="None" or re.search(r"\bno chain controls\b",v,re.I) else (Y,f"chain status unknown {n}")
        if RANK[k[0]]>RANK[o[0]]: o=k
        elif k[0]==o[0]!=G: o=(o[0],o[1]+", "+k[1])
    if o[0]!=R and re.search(r"\b(closed|held)\b",roads.get("ROAD-I80-STATUS",""),re.I): o=(R,"I-80 closed or held")
    return o
def pass_hour(t,pts,alerts,roads,fetched,q):
    """Worst of both places over this hour and the next few, then the chain report. pts: place -> time -> hour."""
    seen=[]
    for i in range(q["look_ahead_hours"]+1):
        for pl,nm in q["points"].items():
            u=t+timedelta(hours=i); _,_,w=score_pass(pts[pl].get(u),[a for a in alerts if a["place"]==pl],q); seen+=[(k,m,i,nm if pl!=q["place"] else "") for k,m in w]
    lv,msg=chain_level(roads); age=(t-fetched).total_seconds()/3600; cs=q["chain_status"]
    if lv!=G and age<cs["yellow_hours"]:
        seen.insert(0,(R,"Caltrans now: "+msg,0,"") if lv==R and age<cs["red_hours"] else (Y,"I-80 had chain controls at the last report" if lv==R else "Caltrans: "+msg,0,""))
    k=worst([G]+[s[0] for s in seen]); top=[s for s in seen if s[0]==k and k!=G]; i0=min((s[2] for s in top),default=0); top=[s for s in top if s[2]==i0]
    main=[s for s in top if not s[3]] or top; why=list(dict.fromkeys((f"{s[3]}: " if s[3] else "")+s[1] for s in main))
    if i0 and why: why[0]="soon after: "+why[0]
    return k,why
def remember(H,places=("RENO","LODGE","SUMMIT","BLUE"),path=None,keep=240,col="Liquid in"):
    """Rain (or another column) by hour, kept across runs. The feed starts at the present hour, so past rain comes from earlier forecasts."""
    path=path or LOG/"liquid.json"; old=json.loads(path.read_text()) if path.exists() else {}; out={}
    for p in places:
        m=dict(old.get(p,{})); first=H[p][0]["Hour"]
        m={k:v for k,v in m.items() if k<first}
        m.update({r["Hour"]:float(r[col]) for r in H[p] if r[col]!=""})
        cut=(datetime.strptime(first,"%Y-%m-%d %H:%M")-timedelta(hours=keep)).strftime("%Y-%m-%d %H:%M"); out[p]={k:m[k] for k in sorted(m) if k>=cut}
    path.write_text(json.dumps(out,indent=0)+"\n"); return out
def past(liquid,t,hours,include=True):
    """Inches in the hours before t (and in t's own hour). None if more than a quarter of those hours are missing."""
    ks=[(t-timedelta(hours=i)).strftime("%Y-%m-%d %H:%M") for i in range(0 if include else 1,hours+1)]; v=[liquid[k] for k in ks if k in liquid]
    s=sum(v); return round(s,3) if len(v)>=.75*len(ks) else None
def frozen(liquid,temps,inches,hours,above,at_most=None):
    """The hours when water from a storm is still frozen on the road. It starts when the road is wet at or below `above` degrees
    and ends when the air gets warmer than that, or `at_most` hours after the storm if that is given. Unknown temperatures do not end it."""
    F="%Y-%m-%d %H:%M"; out=set(); on=None
    for k in sorted(set(liquid)|set(temps)):
        t=datetime.strptime(k,F); d=temps.get(k)
        if d is not None and d>above: on=None; continue
        if d is not None and (past(liquid,t,hours) or 0)>=inches: on=t
        elif on and at_most is not None and t-on>timedelta(hours=at_most-hours): on=None
        if on: out.add(k)
    return out
def load():
    f=json.loads((FACTS/"facts.json").read_text()); H={}
    for r in csv.DictReader(open(FACTS/"hourly.csv")): H.setdefault(r["Place"],[]).append(r)
    return f,H,json.loads((ROOT/"rules.json").read_text())
def parse(rows):
    v=lambda r,k,t=int:None if r[k]=="" else t(float(r[k]))
    return [dict(time=datetime.strptime(r["Hour"],"%Y-%m-%d %H:%M"),temp=v(r,"Temp °F"),chill=v(r,"Wind chill °F"),wind=v(r,"Wind mph"),gust=v(r,"Gust mph"),clouds=v(r,"Sky %"),precip=v(r,"Precip chance %"),liquid=v(r,"Liquid in",float),weather=r["Weather"]) for r in rows]
def shown(d,q):
    """The hours of a day that the place's own section shows. The table at the top shows every hour that was colored."""
    a,z=q["hours"]; return [h for h in d["hours"] if a<=h["hour"]<z]
def night(h): return h<8 or h>=20
def glance(P,date,final):
    """24 slots for one place and day: (color, hour record), or None where the hour has passed or does not matter."""
    d=next((x for x in P["days"] if x["date"]==date),None); by={h["hour"]:(final(d,h),h) for h in d["hours"]} if d else {}
    return [by.get(i) for i in range(24)]
BLOCKS=(0,4,10,16,22,24)   # The feed gives rain, snow and cloud in blocks that start at 4 am, 10 am, 4 pm and 10 pm.
FAR=4                      # Days from today at which bars turn pale.
def cells(slots): return [(i,i+1,(x[0],[x[1]]) if x else None) for i,x in enumerate(slots)]
def blocks(slots):
    """(start, end, (worst color, the hours with that color)). A bar covers only the hours that were colored. The rest stay as single blanks."""
    o=[]
    for a,z in zip(BLOCKS,BLOCKS[1:]):
        i=a
        while i<z:
            if not slots[i]: o.append((i,i+1,None)); i+=1; continue
            j=i
            while j<z and slots[j]: j+=1
            k=worst(x[0] for x in slots[i:j]); o.append((i,j,(k,[x[1] for x in slots[i:j] if x[0]==k]))); i=j
    return o
PERIODS=(("Night",-4,8),("AM",8,12),("PM",12,20))   # Hours from the day's midnight. A day's night starts at 8 pm the evening before.
def week(P,first,final):
    """Seven days of (date, period name, start, end, (worst color, the (date, hour record) pairs with that color) or None)."""
    by={datetime.fromisoformat(d["date"])+timedelta(hours=h["hour"]):(final(d,h),d["date"],h) for d in P["days"] for h in d["hours"]}; o=[]
    for i in range(7):
        t=datetime.fromisoformat(first)+timedelta(days=i)
        for n,a,z in PERIODS:
            s=[by[u] for u in (t+timedelta(hours=j) for j in range(a,z)) if u in by]; k=worst(x[0] for x in s) if s else None
            o.append((t.date().isoformat(),n,a,z,(k,[x[1:] for x in s if x[0]==k]) if s else None))
    return o
SAY={"Reno":"reno","Rose":"rose","Donner":"donner","SF":"sf"}
def caption_errors(s,day):
    """One line per place: an optional headline, then "Place: verdict when (why)". day: place -> its colors that day."""
    e=[]; seen=[]; names="|".join(SAY); L=s.split("\n")
    if ":" not in L[0]: L=L[1:]
    if re.search(r" [-\u2013\u2014] ",s): e.append("put the reason in parentheses, not after a dash")
    if "+" in s: e.append("use a comma or 'and', not a plus sign")
    if re.search(r"\bR[123]\b",s): e.append("say 'chains required', not the Caltrans level")
    for x in L:
        m=re.match(rf"((?:{names})(?:(?:, | and )(?:{names}))*): (.+)$",x)
        if not m: e.append(f"this line does not start with a place and a colon: {x[:40]!r}"); continue
        said=m[2]
        if len(x)>95: e.append(f"the line for {m[1]} is over 95 characters")
        for n in re.findall(names,m[1]):
            cs=day.get(SAY[n],[]); seen.append(n)
            if not cs: e.append(f"{n} has no colored hours that day"); continue
            if not re.search(r"(?<!\S)(good|\?\?|bad|bluebird)(?!\w)",said,re.I): e.append(f"{n} needs a verdict: good, ?? or bad")
            for w,k in(("good",G),("??",Y),("bad",R)):
                if re.search(rf"(?<!\S){re.escape(w)}(?!\w)",said,re.I) and k not in cs: e.append(f"{n} is called {w}, but has no {k} hour")
                if re.search(rf"(?<!\S){re.escape(w)} all day\b",said,re.I) and set(cs)!={k}: e.append(f"{n} is called {w} all day, but not every hour is {k}")
    miss=[n for n,p in SAY.items() if day.get(p) and n not in seen]
    if miss: e.append("no verdict for "+", ".join(miss))
    if len(seen)!=len(set(seen)): e.append("a place appears twice")
    return e
def days_shown(C):
    """The first day, then every day with at least 18 colored hours. The feed's last day is often cut short."""
    n={}
    for P in C["places"].values():
        for d in P["days"]: n[d["date"]]=max(n.get(d["date"],0),len(d["hours"]))
    ds=sorted(n); return [d for d in ds if d==ds[0] or n[d]>=18]
SHORE=re.compile(r"Surf|Coastal|Beach|Rip Current")
def day_alerts(alerts,rules,dates,now=None):
    """For each day, NWS alerts in few words: (kind, places, name, times), in the order of the table. Shore alerts share one entry.
    A Winter Weather Advisory is left out where a blizzard or winter storm warning covers the same place that day."""
    hh=lambda t:f"{t.hour%12 or 12}{f':{t.minute:02d}' if t.minute else ''} {'am' if t.hour<12 else 'pm'}"; own={pl:q["short"] for q in rules.values() if isinstance(q,dict) for pl in q.get("points",[q["place"]])}; out={}
    for n,iso in enumerate(dates):
        d0=datetime.fromisoformat(iso); d1=d0+timedelta(days=1); m={}
        for a in alerts:
            if a["place"] not in own: continue
            s,e=(datetime.fromisoformat(a[k]).replace(tzinfo=None) if a[k] else None for k in("start","end"))
            if (s and s>=d1) or (e and e<=d0): continue
            if s and now and s<=now: s=None
            nm="shore alerts" if SHORE.search(a["name"]) else a["name"]; k=(nm,own[a["place"]]); v=(s if s and s>d0 else None,e if e and e<d1 else None)
            m[k]=v if k not in m else (None if None in(m[k][0],v[0]) else min(m[k][0],v[0]),None if None in(m[k][1],v[1]) else max(m[k][1],v[1]))
        for nm,pl in list(m):
            if nm=="Winter Weather Advisory" and any((x,pl) in m for x in("Blizzard Warning","Winter Storm Warning")): del m[nm,pl]
        g={}; order=list(dict.fromkeys(own.values()))
        for (nm,pl),(s,e) in sorted(m.items(),key=lambda x:(x[1][0] or d0,order.index(x[0][1]))): g.setdefault(nm,{}).setdefault(" ".join(x for x in(f"from {hh(s)}" if s else "",f"until {hh(e)}" if e else "") if x),[]).append(pl)
        kind=lambda nm:"shore" if nm=="shore alerts" else "warning" if nm.endswith("Warning") else "watch" if nm.endswith("Watch") else "advisory"
        rank=("warning","advisory","watch","shore"); say=lambda p:p[0] if len(p)==1 else ", ".join(p[:-1])+" and "+p[-1]
        out[iso]=[(k,say(p),nm,w) for _,_,k,p,nm,w in sorted((order.index(p[0]),rank.index(kind(nm)),kind(nm),sorted(p,key=order.index),nm,w) for nm,v in g.items() for w,q in v.items() for p in [sorted(q,key=order.index)])]
    return out
def colors(f,H,rules,liquid,temps):
    def ice(pl,w): return frozen(liquid[pl],temps[pl],w["liquid_inches"],w["past_hours"],w["frozen_until_above"],w.get("frozen_at_most_hours"))
    key=lambda t:t.strftime("%Y-%m-%d %H:%M")
    now=datetime.fromisoformat(f["fetched"]).replace(tzinfo=None,minute=0,second=0,microsecond=0); out={}
    rs=f["resort"]; base=nums(rs.get("RESORT-BASE")); new=nums(rs.get("RESORT-NEWSNOW")); q=rules["rose"]
    ctx=dict(base=min(base) if base else None,new_snow=max(new) if new else None,lifts=lifts(rs,q["core_lifts"]))
    top={h["time"]:h["wind"] for h in parse(H[q["also_show_wind_from"]])}
    for name in [k for k,v in rules.items() if isinstance(v,dict)]:
        q=rules[name]; pl=q["place"]; a,z=q.get("color_hours",q["hours"]); al=[x for x in f["alerts"] if x["place"]==pl]; days=[]
        if q["kind"]=="pass":
            D=q["dry"]; held={x:ice(x,q["ice"]) for x in q["points"]}; pts={x:{h["time"]:{**h,"frozen":key(h["time"]) in held[x],"wet12":past(liquid[x],h["time"],D["past_hours"]),"wet24":past(liquid[x],h["time"],D["cold_past_hours"])} for h in parse(H[x])} for x in q["points"]}
        for h in parse(H[pl]):
            if not a<=h["time"].hour<z or h["time"]<now: continue
            d=h["time"].date().isoformat()
            if not days or days[-1]["date"]!=d: days.append(dict(date=d,label=h["time"].strftime("%A, %B ")+str(h["time"].day),hours=[]))
            if q["kind"]=="pass":
                h=pts[pl][h["time"]]; low=next(x for x in q["points"] if x!=pl); b=pts[low].get(h["time"]) or {}
                parts=score_pass(h,al,q)[1]; parts.update({"low_"+k:v for k,v in score_pass(pts[low].get(h["time"]),[],q)[1].items()})
                h={**h,**{"low_"+k:b.get(k) for k in("temp","precip","liquid")}}; c,why=pass_hour(h["time"],pts,f["alerts"],f["roads"],now,q)
            elif q["kind"]=="drive":
                h["wet"]=past(liquid[pl],h["time"],q["wet_road"]["past_hours"]) if "wet_road" in q else None; h["frozen"]="wet_road" in q and key(h["time"]) in ice(pl,q["wet_road"]); c,parts,why=score_drive(h,al,q)
            else:
                h["liquid24"]=past(liquid[pl],h["time"],24,False); h["summit_wind"]=top.get(h["time"]); c,parts,why=score_hour(h,{**ctx,"alerts":al,"first_day":len(days)==1},q)
            days[-1]["hours"].append(dict(hour=h["time"].hour,color=c,parts=parts,why=why,**{k:v for k,v in h.items() if k!="time"}))
        for d in days:
            d["color"]=NAME[sorted(RANK[x["color"]] for x in d["hours"])[len(d["hours"])//2]]; d["fact"]=f"{pl}-{datetime.fromisoformat(d['date']).strftime('%a%d').upper()}-DAY"; d["nws"]=f["days"].get(d["fact"],{}).get("weather","Not given")
        out[name]=dict(days=days)
        if q["kind"]=="pass": out[name].update(chains=list(chain_level(f["roads"])),weather_now=worst(score_pass(pts[x].get(now),[y for y in f["alerts"] if y["place"]==x],q)[0] for x in pts))
    out["rose"].update(base=ctx["base"],lifts=ctx["lifts"],resort_updated=f["resort_updated"])
    return dict(facts_fetched=f["fetched"],places=out)
def checkup(f,H,A,allrules,prev):
    """Things a person would find odd. Printed for the reviewer, never used for a color."""
    C=A["places"]["rose"]; rules=allrules["rose"]; o=[]; say=o.append; now=datetime.fromisoformat(f["fetched"]).replace(tzinfo=None)
    st=f["stations"].get(rules["station"],{}); w=nums(st.get("wind")); cur=H[rules["place"]][0]; top=H[rules["also_show_wind_from"]][0]
    if w and "Stale" not in st.get("flag",""):
        say(f"INFO station wind {w[0]} mph at {st['read_at']}. Forecast for this hour: lodge {cur['Wind mph']}, summit {top['Wind mph']}.")
        if abs(w[0]-int(cur["Wind mph"] or 0))>15: say("ODD station wind and lodge forecast differ by more than 15 mph.")
    else: say("ODD the mountain station has no fresh wind reading.")
    for d in C["days"]:
        cl=[h["clouds"] for h in d["hours"] if h["clouds"] is not None]; m=sum(cl)/len(cl) if cl else None
        if m is None: say(f"ODD {d['date']}: no cloud data."); continue
        if re.match(r"(Mostly )?Sunny",d["nws"]) and m>62 or re.match(r"(Mostly )?Cloudy|Snow",d["nws"]) and m<38: say(f"ODD {d['date']}: NWS says '{d['nws']}' but hourly cloud averages {m:.0f}%.")
    if C["base"] is None: say("ODD base depth is missing.")
    if "unknown" in C["lifts"].values(): say(f"ODD a core lift has no status: {C['lifts']}.")
    if prev:
        p=prev[-1]
        if p["base"] and C["base"] and abs(p["base"]-C["base"])>24: say(f"ODD base went from {p['base']} to {C['base']} inches since {p['at']}.")
        old=[x for x in prev if x["resort_updated"]==f["resort_updated"]]
        if old and now-datetime.fromisoformat(old[0]["at"]).replace(tzinfo=None)>timedelta(hours=30): say(f"ODD the resort report has not changed since {old[0]['at']}.")
        if len(prev)>=14 and len({x["first_color"] for x in prev[-14:]})==1: say(f"ODD the last 14 runs all came out {prev[-1]['first_color']}.")
    for q in [v for v in allrules.values() if isinstance(v,dict) and v["kind"]=="drive"]:
        st=f["stations"].get(q["station"],{}); cur=H[q["place"]][0]; m=re.match(r"-?\d+",st.get("temp",""))
        if m and "Stale" not in st.get("flag",""):
            say(f"INFO {q['place']} station {m[0]}°F at {st['read_at']}. Forecast for this hour: {cur['Temp °F']}°F.")
            if cur["Temp °F"]!="" and abs(int(m[0])-int(cur["Temp °F"]))>8: say(f"ODD {q['place']} station and forecast differ by more than 8 degrees.")
    if any(h["wet"] is None for h in A["places"]["reno"]["days"][0]["hours"]): say("ODD recent rain in Reno is not known, so near-freezing hours are yellow.")
    used={pl:v["red_alerts"]+v.get("yellow_alerts",[]) for v in allrules.values() if isinstance(v,dict) for pl in v.get("points",[v["place"]])}
    d=A["places"]["donner"]; say(f"INFO I-80 now: {d['chains'][1] or 'no chain controls'}. The weather rules alone say {d['weather_now']} for this hour.")
    if d["chains"][0]==R and d["weather_now"]!=R: say("ODD I-80 has chain controls or a hold, but the weather rules did not see it. If this recurs, the pass limits are too loose.")
    if d["chains"][0]==Y: say("ODD the I-80 chain status could not be read.")
    for a in f["alerts"]:
        if a["place"] in used and a["name"] not in used[a["place"]]: say(f"INFO no rule uses {a['id']}: {a['name']}, {a['start']} to {a['end']}.")
    n=sum(v.startswith("Unknown") for v in f["resort"].values())
    if n: say(f"ODD {n} resort values are unknown.")
    return o
def check_review(rv,f,C):
    e=[]; ids=set(f["ids"]); byd={p:{d["date"]:{h["hour"]:h for h in d["hours"]} for d in v["days"]} for p,v in C["places"].items()}
    if rv.get("facts_fetched")!=f["fetched"]: e.append("facts_fetched does not match the current facts")
    if rv.get("verdict") not in("ok","adjusted","fixed","problem"): e.append("verdict must be ok, adjusted, fixed or problem")
    cap=rv.get("captions"); want=days_shown(C)
    new={(c.get("place"),c.get("day"),h):c.get("to") for c in (rv.get("changes") if isinstance(rv.get("changes"),list) else []) if isinstance(c,dict) for h in (c.get("hours") or [])}
    final=lambda p,d:[new.get((p,d,h),x["color"]) for h,x in byd.get(p,{}).get(d,{}).items()]   # Captions describe the colors after the review.
    if not isinstance(cap,dict) or sorted(cap)!=want: e.append(f"captions must have one entry for each of these days: {', '.join(want)}"); cap={}
    for d,x in cap.items():
        if not isinstance(x,str) or not 15<=len(x)<=320: e.append(f"caption {d} must be 15 to 320 characters"); continue
        e+=[f"caption {d}: {m}" for m in caption_errors(x,{p:final(p,d) for p in SAY.values()})]
    for k in("changes","concerns","proposals"):
        if not isinstance(rv.get(k),list): e.append(f"{k} must be a list")
    if e: return e
    if rv["verdict"]=="ok" and rv["changes"]: e.append("verdict is ok but there are changes")
    if rv["verdict"]=="problem" and not rv["concerns"]: e.append("a problem needs at least one concern")
    ok={int(x) for x in re.findall(r"\d+",json.dumps(C)+json.dumps(f))}|set(range(0,32))
    for d,s in cap.items():
        for x in re.findall(r"\d+",s):
            if int(x) not in ok: e.append(f"caption {d} uses the number {x}, which is not in the facts")
        ski=final("rose",d)
        if re.search("bluebird",s,re.I) and 2*ski.count(G)<=len(ski): e.append(f"caption {d} says bluebird, but most ski hours at Mt. Rose are not green")
    for c in rv["changes"]:
        t=f"change {c.get('place')} {c.get('day')} {c.get('hours')}"
        if c.get("to") not in RANK or c.get("kind") not in("judgment","data_error") or len(c.get("why",""))<10 or not c.get("hours"): e.append(t+": needs hours, to, kind (judgment or data_error) and why"); continue
        if not c.get("evidence") or not set(c["evidence"])<=ids: e.append(t+": evidence must be fact IDs from the facts page")
        for h in c["hours"]:
            old=byd.get(c.get("place"),{}).get(c.get("day"),{}).get(h)
            if not old: e.append(t+f": no such hour {h}")
            elif RANK[c["to"]]<RANK[old["color"]] and (c["kind"]!="data_error" or c["to"]==G): e.append(t+": a color may be raised only to yellow, and only for a data_error")
            elif c["to"]==old["color"]: e.append(t+": that is already the color")
    return e
MARK={G:"●",Y:"▲",R:"■"}; WORD={G:"Go",Y:"??",R:"No"}; SAID={**WORD,Y:"Maybe"}; SAY_IT={**WORD,Y:"Unclear"}   # In sentences and tooltips, yellow reads as "unclear".   # A screen reader may skip "??", so it hears "maybe".
aloud=lambda s:s.replace("??",'<span aria-hidden="true">??</span><span class="sr">maybe</span>')
NIGHT='<svg class="moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 14.5A9.5 9.5 0 0 1 9.5 3 9.5 9.5 0 1 0 21 14.5z"/></svg><span class="sr">Night</span>'
TITLE="Steve&#39;s Weather Webpage"
# Saved to a phone's home screen, the page has no reload button and wakes up as it was left. So it looks for a newer copy of itself.
# It reloads only for a new version, and only once per version, so a stale cache cannot make it loop.
FRESH="""const mine=document.body.dataset.v;let last=0;
const check=async()=>{if(Date.now()-last<3e4)return;last=Date.now();try{const r=await fetch(location.pathname+location.search,{cache:'reload',signal:AbortSignal.timeout?.(15000)});if(!r.ok)return;const v=(await r.text()).match(/<body data-v="(\\w+)"/)?.[1];
if(v&&v!==mine){let seen;try{seen=sessionStorage.getItem('v');sessionStorage.setItem('v',v)}catch{}if(seen!==v)location.reload()}}catch{}};
const wake=()=>{if(document.visibilityState==='visible'){mark();old();check()}};document.addEventListener('visibilitychange',wake);addEventListener('pageshow',wake)"""
AP=("Jan.","Feb.","March","April","May","June","July","Aug.","Sept.","Oct.","Nov.","Dec.")   # Month names in AP style.
INTRO="Conditions at a glance"
NAV={"reno":"Reno","rose":"Mt. Rose","donner":"Donner","sf":"SF"}
INTRO_HTML='Conditions at a glance<br><span class="caps"><a href="#reno">Reno</a><a href="#rose">Mt. Rose</a><a href="#donner">Donner</a><a href="#sf">SF</a></span>'
def render(f,C,rules,rv):
    E=lambda s:html.escape(str(s)); hh=lambda h:f"{h%12 or 12} {'am' if h<12 else 'pm'}"; ch={}
    for c in (rv or {}).get("changes",[]):
        for h in c["hours"]: ch[(c["place"],c["day"],h)]=c
    fin=lambda p,d,h: ch[(p,d["date"],h["hour"])]["to"] if (p,d["date"],h["hour"]) in ch else h["color"]
    chip=lambda c,extra="":f'<span class="c {c}" title="{SAY_IT[c]}"><span aria-hidden="true">{MARK[c]}</span><span class="sr">{SAID[c]}</span>{extra}</span>'
    calm=dict(donner="dry road, light wind",reno="roads look fine",sf="roads look fine",rose="sunny, calm enough, open")
    def runs(p,d):
        o=[]
        for h in d["hours"]:
            k=fin(p,d,h); y=ch.get((p,d["date"],h["hour"])); w=("Claude: "+y["why"]) if y else ", ".join(h["why"]) or calm[p]
            z=w if y else re.sub(r"\d+","#",w)
            if o and o[-1][0]==k and o[-1][4]==z: o[-1][2]=h["hour"]+1
            else: o.append([k,h["hour"],h["hour"]+1,w,z])
        return o
    ROWS=dict(reno=[("Temp, °F","ice","temp"),("Rain, past 12 h, in","ice","wet"),("Snow or rain, %","snow","precip"),("This hour, in","rain","liquid"),("Wind, mph","wind","wind"),("Gusts, mph","gusts","gust")],
        rose=[("Wind, mph","wind","wind"),("Gusts, mph","gusts","gust"),("Clouds, %","clouds","clouds"),("Snow or rain, %","precip","precip"),("Wind chill, °F",None,"chill"),("Summit wind, mph",None,"summit_wind")])
    ROWS["sf"]=[("Temp, °F",None,"temp")]+ROWS["reno"][2:]
    ROWS["donner"]=[("Summit temp, °F","ice","temp"),("Summit, past 12 h, in","ice","wet12"),("Summit snow or rain, %","precip","precip"),("Summit this hour, in","precip","liquid"),("Summit wind, mph","wind","wind"),("Summit gusts, mph","gusts","gust"),("Blue Canyon temp, °F","low_ice","low_temp"),("Blue Canyon snow or rain, %","low_precip","low_precip"),("Blue Canyon this hour, in","low_precip","low_liquid")]
    val=lambda v:"–" if v is None else f"{v:.2f}" if isinstance(v,float) else v
    at=datetime.fromisoformat(f["fetched"])
    dates=days_shown(C); caps=(rv or {}).get("captions",{}); al=day_alerts(f["alerts"],rules,dates,datetime.fromisoformat(f["fetched"]).replace(tzinfo=None))
    def mark(k,far,blue=False): return f'<span class="m {"b" if blue else k[0]}{" far" if far else ""}" aria-hidden="true">{MARK[k]}</span><span class="sr">{"Bluebird" if blue else SAID[k]}</span>'
    BB=rules["rose"].get("bluebird_clouds_max")
    def bluebird(p,k,hs):
        """A green Mt. Rose box where every hour has a nearly clear sky. Display only: the color stays green."""
        return p=="rose" and k==G and BB is not None and bool(hs) and all(h.get("clouds") is not None and h["clouds"]<=BB for h in hs)
    def reasons(p,iso,hs):
        w=[("Claude: "+ch[(p,iso,h["hour"])]["why"]) if (p,iso,h["hour"]) in ch else ", ".join(h["why"]) or calm[p] for h in hs]; return "; ".join(list({re.sub(r"\d+","#",x):x for x in reversed(w)}.values())[::-1][:2])
    def day(n,iso):
        t=datetime.fromisoformat(iso); near={0:"Today",1:"Tomorrow"}.get((t.date()-at.date()).days); far=(t.date()-at.date()).days>=FAR
        o=f'<section class="day" id="d{iso}" data-date="{iso}"><h2><b data-w="{t:%A}" data-d="{t:%B} {t.day}">{near or t.strftime("%A")}</b> <span>{f"{t:%A}, " if near else ""}{t:%B} {t.day}</span></h2>'
        o+=f'<table class="gl"><thead><tr><td></td>'+"".join(f'<th colspan="4" scope="colgroup"{" class=n" if night(i) else ""}>{hh(i)}</th>' for i in range(0,24,4))+"</tr></thead><tbody>"
        for p,P in C["places"].items():
            o+=f'<tr><th scope="row"><a href="#{p}">{E(rules[p]["short"])}</a></th>'
            for a,z,x in (cells if near else blocks)(glance(P,iso,lambda d,h:fin(p,d,h))):
                sh=sum(night(i) for i in range(a,z)); part=0<sh<z-a; cls=("n " if sh==z-a else "")+("s" if a%4==0 else "")
                g=f"linear-gradient(90deg,{'var(--n)' if night(a) else 'transparent'} {100*next(i-a for i in range(a,z) if night(i)!=night(a))/(z-a):.1f}%,{'transparent' if night(a) else 'var(--n)'} 0)" if part else ""
                o+=f'<td class="{cls}" colspan="{z-a}" data-h="{a}" data-z="{z}"'+(f' style="background:{g}"' if g else "")
                if not x: o+='><span class="x" aria-hidden="true">–</span><span class="sr">not covered</span></td>'; continue
                k,hs=x; own=[h["hour"] for h in hs]; at_=f" (from {hh(own[0])} to {hh(own[-1]+1)})" if len(own)<z-a else ""
                o+=f' title="{E(rules[p]["short"])}, {hh(a)}{"" if z-a==1 else " to "+hh(z)}: {"bluebird" if bluebird(p,k,hs) else SAY_IT[k].lower()}{at_}. {E(reasons(p,iso,hs))}">{mark(k,far,bluebird(p,k,hs))}</td>'
            o+="</tr>"
        o+="</tbody></table>"
        if al[iso]: o+='<p class="al"><a href="facts/#alerts">NWS</a>: '+" ".join(f'<span class="a {k}">{E(pl)}: <b>{E(nm)}</b>{" "+E(w) if w else ""}</span>' for k,pl,nm,w in al[iso])+"</p>"
        if caps.get(iso): o+='<div class="cap">'+"".join(f"<p><b>{E(x)}</b></p>" if ":" not in x else f"<p><b>{E(x.split(':',1)[0])}:</b>{re.sub(r"(?<!\S)\?\?(?!\w)","unclear",E(x.split(':',1)[1]))}</p>" for x in caps[iso].split("\n"))+"</div>"
        return o+"</section>"
    def ahead():
        first=at.date().isoformat(); ds=[at.date()+timedelta(days=i) for i in range(7)]
        o=f'<section class="week"><h2><b>Next 7 Days</b> <span>{AP[ds[0].month-1]} {ds[0].day} – {AP[ds[-1].month-1]} {ds[-1].day}</span></h2>'+'<table class="gl wk"><thead><tr><td></td>'+"".join(f'<th colspan="3" scope="colgroup" class="s"><a href="#d{d.isoformat()}">{d:%a} <span>{d.day}</span></a></th>' for d in ds)+"</tr><tr><td></td>"
        o+="".join(f'<th scope="col" class="{"n s" if n=="Night" else ""}">{NIGHT if n=="Night" else n}</th>' for _ in ds for n,_,_ in PERIODS)+"</tr></thead><tbody>"
        for p,P in C["places"].items():
            o+=f'<tr><th scope="row"><a href="#{p}"><span class="big">{E(rules[p]["title"])}</span><span class="tiny">{E(rules[p]["short_title"])}</span></a></th>'
            for iso,n,a,z,x in week(P,first,lambda d,h:fin(p,d,h)):
                o+=f'<td class="{"n s" if n=="Night" else ""}" data-date="{iso}" data-h="{a}" data-z="{z}"'
                if not x: o+='><span class="x" aria-hidden="true">–</span><span class="sr">not covered</span></td>'; continue
                k,hs=x; d0,h0=hs[0]; why=reasons(p,d0,[h for d,h in hs if d==d0])
                o+=f' title="{E(rules[p]["short"])}, {datetime.fromisoformat(iso):%a} {n if n!="Night" else "night"}: {"bluebird" if bluebird(p,k,[h for d,h in hs]) else SAY_IT[k].lower()}. {E(why)}">{mark(k,(datetime.fromisoformat(iso).date()-at.date()).days>=FAR,bluebird(p,k,[h for d,h in hs]))}</td>'
            o+="</tr>"
        return o+f'</tbody></table><p class="fine why">Each box shows the conditions of the worst hour from <span class="nw">8pm–8am</span>, <span class="nw">8am–noon</span>, or <span class="nw">noon–8pm</span>.</p></section>'
    def top():
        near=[d for d in dates if (datetime.fromisoformat(d).date()-at.date()).days<2]; rest=[d for d in dates if d not in near]
        o="".join(day(n,d) for n,d in enumerate(near))
        if rest: o+='<p class="fine coarse">Past tomorrow the forecast mostly comes in six-hour blocks. Each bar is one block and shows its worst hour. Pale bars start on the fifth day. Read them as a lean, not a promise.</p>'
        return o+"".join(day(n+2,d) for n,d in enumerate(rest))
    def block(p):
        P=C["places"][p]; q=rules[p]; days=[{**d,"hours":shown(d,q)} for d in P["days"] if shown(d,q)]; o=f'<section id="{p}"><h2>{E(q["title"])}</h2>'
        for i,d in enumerate(days[:q["hourly_days"]]):
            hs=d["hours"]; o+=f'<details{" open" if i==0 else ""}><summary>{E(d["label"])}, hour by hour</summary><ul>'+"".join(f"<li>{chip(k)} <b>{hh(a)} to {hh(b)}:</b> {E(w)}</li>" for k,a,b,w,_ in runs(p,d))+'</ul><div class="scroll"><table class="hr"><thead><tr><th></th>'+"".join(f"<th>{hh(h['hour'])}</th>" for h in hs)+'</tr></thead><tbody><tr class="all"><th scope="row">Overall</th>'+"".join(f"<td>{chip(fin(p,d,h))}{'*' if (p,d['date'],h['hour']) in ch else ''}</td>" for h in hs)+"</tr>"
            for lab,k,f_ in ROWS[p]: o+=f'<tr><th scope="row">{lab}</th>'+"".join(f'<td class="{h["parts"].get(k,"") if k else ""}">{val(h[f_])}</td>' for h in hs)+"</tr>"
            o+="</tbody></table></div></details>"
        if p=="rose": o+=f'<p class="fine">Base {val(P["base"])} in at the low end. {E("; ".join(f"{k}: {v}" for k,v in P["lifts"].items()))}. Resort report: {E(P["resort_updated"])}. Lift status counts only for the first day shown.</p>'
        elif p=="donner": o+=f'<p class="fine">Pick the hour you reach the pass. Each mark is the worst of the next {q["look_ahead_hours"]+1} hours at the summit and Blue Canyon. The table shows one hour at a time, as rain or melted snow. Caltrans at the time of the facts: {E(P["chains"][1] or "no chain controls")}. Controls change fast, so <a href="https://donnerlakeinn.com/current-conditions/">check the live report</a> before you leave.</p>'
        elif p=="reno": o+='<p class="fine">No source here reports the state of Reno streets. Ice is worked out from air temperature and recent rain or snow.</p>'
        ks=list(C["places"]); nx=ks[ks.index(p)+1] if ks.index(p)+1<len(ks) else None
        return o+f'<nav class="jump"><a href="#top">↑ Top</a>'+(f'<a href="#{nx}">Next: {NAV[nx]} ↓</a>' if nx else '')+'</nav></section>'
    warn='<p class="bad">Claude found a problem. Do not rely on these colors.</p>' if rv and rv["verdict"]=="problem" else ""
    b="".join(block(p) for p in C["places"])
    if rv:
        note=f'<p class="by">Reviewed by Claude: {dict(ok="no changes",adjusted="colors adjusted, marked *",fixed="something was repaired",problem="problem found")[rv["verdict"]]}.</p>'
        if rv["concerns"] or rv["proposals"]: note+="<ul>"+"".join(f"<li>{E(x)}</li>" for x in rv["concerns"])+"".join(f"<li>Suggested rule change: {E(x)}</li>" for x in rv["proposals"])+"</ul>"
    else: note='<p class="by">Colors come from the rules alone. Claude has not reviewed this run, so the days have no captions yet.</p>'
    when=at.strftime("%A, %B ")+f"{at.day}, "+at.strftime("%I:%M %p").lstrip("0").lower()
    q=rules["rose"]; B=q["base_inches"]; tr=lambda *c:"<tr><th scope=row>"+c[0]+"</th>"+"".join(f"<td>{x}</td>" for x in c[1:])+"</tr>"; hd=f"<thead><tr><th></th><th>Go</th><th>{aloud('??')}</th><th>No</th></tr></thead>"
    rose="".join(tr(E(x["label"]),f"{x['green_max']}{'%' if x['unit']=='%' else ' mph'} or less",f"{x['green_max']+1} to {x['red_min']-1}",f"{x['red_min']} or more") for x in q["limits"].values())+tr("Base depth",f"{B['green_min']} in or more",f"{B['red_below']} to {B['green_min']-1}",f"Under {B['red_below']}")+tr("Core lifts","All open or scheduled","Some closed or unknown","All closed")
    def drive(n):
        w,g=n["limits"]["wind"],n["limits"]["gusts"]; k=n["snow"]; hr=n["heavy_rain_inches_per_hour"]; I=n.get("ice_temp"); W=n.get("wet_road")
        o=tr("Ice, when roads are wet",f"Above {I['yellow_max']}°F",f"{I['red_max']+1} to {I['yellow_max']}°F",f"{I['red_max']}°F or below, or freezing rain") if I else ""
        o+=tr("Rain",f"Under {hr} in an hour",f"{hr} or more","Never by itself")+tr("Wind",f"Under {w['yellow_min']} mph",f"{w['yellow_min']} to {w['red_min']-1}",f"{w['red_min']} or more")+tr("Gusts",f"Under {g['yellow_min']} mph",f"{g['yellow_min']} to {g['red_min']-1}",f"{g['red_min']} or more")+tr("Snow",f"Under {k.get('cold_chance_percent',k['likely_percent'])}% chance",f"{k['likely_percent']}% or more, above {k['red_max_temp']}°F"+(f", or {k['cold_chance_percent']}% at {k['red_max_temp']}°F or below" if "cold_chance_percent" in k else ""),f"{k['likely_percent']}% or more, at {k['red_max_temp']}°F or below")
        return f'<h3>{E(n["title"])}</h3><div class="scroll"><table>{hd}<tbody>{o}</tbody></table></div><p>'+(f"Roads count as wet after {W['liquid_inches']} inches in the past {W['past_hours']} hours. If that water freezes, the road counts as icy until the air gets above {W['frozen_until_above']}°F. " if W else "There is no ice rule here. ")+f"Yellow alerts: {E(', '.join(n['yellow_alerts']).lower())}. Red alerts: {E(', '.join(n['red_alerts']).lower())}.</p>"
    def pas(n):
        w,g=n["limits"]["wind"],n["limits"]["gusts"]; D,S,I,K=n["dry"],n["snow"],n["ice"],n["chain_status"]
        o=tr("Chance of rain or snow",f"{D['chance_max']}% or less, none forecast",f"{D['chance_max']+1}% or more","See snow and rain")+tr("Snow, as melted water","None",f"Flurries: under {S['red_inches_per_hour']} in an hour and under {S['red_percent']}%",f"More than that at {S['max_temp']}°F or below, or {S['heavy_inches_per_hour']} in an hour at any temperature")
        o+=tr("Rain","None",f"Under {n['heavy_rain_inches_per_hour']} in an hour",f"{n['heavy_rain_inches_per_hour']} or more")+tr("Road",f"Dry for {D['past_hours']} hours, or {D['cold_past_hours']} at {D['cold_temp']}°F or below","Wet, above freezing",f"{I['liquid_inches']} in or more in {I['past_hours']} hours, at {I['max_temp']}°F or below. Holds until it thaws, or {I['frozen_at_most_hours']} hours after the snow")
        o+=tr("Wind",f"Under {w['yellow_min']} mph",f"{w['yellow_min']} to {w['red_min']-1}, dry",f"{w['red_min']} or more, or {w['yellow_min']} with rain or snow")+tr("Gusts",f"Under {g['yellow_min']} mph",f"{g['yellow_min']} to {g['red_min']-1}, dry",f"{g['red_min']} or more, or {g['yellow_min']} with rain or snow")
        o+=tr("Chain controls now","None",f"Any, {K['red_hours']} to {K['yellow_hours']} hours later",f"Any, for the next {K['red_hours']} hours")
        return f'<h3>{E(n["title"])}</h3><div class="scroll"><table>{hd}<tbody>{o}</tbody></table></div><p>Yellow alerts: {E(", ".join(n["yellow_alerts"]).lower())}. Red alerts: {E(", ".join(n["red_alerts"]).lower())}.</p>'
    src=f'<p class="src">Updated {AP[at.month-1]} {at.day} at {at.hour%12 or 12}:{at:%M}{"am" if at.hour<12 else "pm"} · Sources: <a href="facts/">Data</a>, <a href="#rules" id="how">Criteria</a></p>'
    css=""":root{color-scheme:light dark;--bg:light-dark(#fff,#101214);--ink:light-dark(#14181c,#eef1f3);--mute:light-dark(#59626b,#a3adb6);--line:light-dark(#dde2e6,#30363c);--g:light-dark(#0b7a3b,#3ecb78);--y:light-dark(#8f5c00,#f5bd3d);--r:light-dark(#c01f2e,#ff7480);--gb:light-dark(#d8f3e1,#123822);--yb:light-dark(#ffecbd,#40300a);--rb:light-dark(#fbdadd,#45171c)}
*{box-sizing:border-box;min-width:0}html{-webkit-text-size-adjust:100%;text-size-adjust:100%}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}main{max-width:860px;margin:auto;padding:24px 16px 64px}
h1{font-size:34px;line-height:1.1;margin:0 0 4px}h2{font-size:22px;margin:36px 0 2px}p{margin:6px 0;max-width:68ch}.by,.nws,.fine{color:var(--mute);font-size:14px}
.bad,#old{background:var(--rb);color:var(--r);font-weight:700;padding:10px 14px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:center}th{font-weight:600;font-size:14px;white-space:nowrap}th[scope=row]{text-align:left}
.green{color:var(--g);background:var(--gb)}.yellow{color:var(--y);background:var(--yb)}.red{color:var(--r);background:var(--rb)}.c{position:relative;display:inline-block;min-width:30px;padding:2px 6px;border-radius:5px;text-align:center;font-weight:700}.hr th[scope=row]{position:sticky;left:0;background:var(--bg);z-index:1}h3{font-size:16px;margin:18px 0 4px}
.notes{margin-top:30px;border-top:1px solid var(--line);padding-top:6px;font-size:15px}ul{padding:0;list-style:none}li{margin:7px 0}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}a{color:inherit}details{margin-top:18px}.rules{margin-top:36px}summary{cursor:pointer;font-weight:700}
:root{--n:light-dark(#e6e9ec,#262b30)}.day,.week{margin-top:30px}.day h2,.week h2{font-size:16px;font-weight:400;color:var(--mute);margin:0}.day h2 b,.week h2 b{color:var(--ink);font-size:20px;margin-right:4px}.cap{font-size:17px;line-height:1.4;margin:4px 0 0}.cap p{margin:0;max-width:none}.al{font-size:13px;line-height:1.45;margin:4px 0 0;max-width:none;color:var(--mute)}.a{display:inline-block;margin-right:12px}.a b{font-weight:600}.a.warning b{color:var(--r)}.a.advisory b{color:var(--y)}.a.watch b{color:var(--ink)}.a.shore b{font-weight:400}.coarse{margin-top:30px;border-top:1px solid var(--line);padding-top:12px}
.gl{table-layout:fixed;margin:8px 0 0}.gl thead td,.gl tbody th{width:84px}.gl th,.gl td{border:0;padding:3px 2px;text-align:left}.gl thead th{font-size:12px;font-weight:500;color:var(--mute);padding:4px 3px;border-left:1px solid var(--line)}
.gl tbody tr{border-top:1px solid var(--line)}.gl tbody th{font-size:15px}.gl tbody td{text-align:center;position:relative}.gl td.s{border-left:1px solid var(--line)}.gl .n,.nk{background:var(--n)}.gl a{text-decoration:none}.gl a:hover{text-decoration:underline}.wk thead th,.wk thead tr:first-child th{text-align:center;border-left:0;padding:3px 0}.wk thead tr:first-child th{font-size:14px;font-weight:700;color:var(--ink)}.wk thead .s,.wk td.s{border-left:1px solid var(--line)}.wk thead th{font-size:11px}.moon{width:15px;height:15px;fill:#14171a;vertical-align:middle}@media(prefers-color-scheme:dark){.moon{fill:#fff}}.wk .tiny{display:none}.wk thead td,.wk tbody th{width:196px}.intro{font-size:18px;line-height:1.4;margin:4px 0 0;color:var(--mute)}.why{margin:8px 0 0;max-width:none}header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}header .key{flex:none;margin:2px 0 0;font-size:15px;line-height:1.3;color:var(--ink)}header .key li{margin:0 0 4px;white-space:nowrap}header .key .m{margin-right:4px}.caps{display:inline-flex;flex-wrap:wrap;gap:6px;vertical-align:middle;margin:6px 0 0 -1px}.caps a{display:inline-block;padding:2px 11px;border:1px solid var(--line);border-radius:999px;color:var(--ink);text-decoration:none;font-size:15px;line-height:1.5;white-space:nowrap}.caps a:hover{background:var(--line)}@media(max-width:640px){.caps{gap:5px}.caps a{padding:1px 8px;font-size:14px}}.jump{display:flex;gap:8px;margin:14px 0 0}.jump a{padding:2px 11px;border:1px solid var(--line);border-radius:999px;color:var(--ink);text-decoration:none;font-size:14px;line-height:1.5}.before .warn{position:absolute;top:14px;right:16px;width:34px;height:30px}.before{position:relative;margin:32px 0 0;padding:4px 18px 10px;border:2px solid var(--line);border-radius:10px;font-size:16px;line-height:1.5}.before h2{margin-top:12px}.before ul{padding-left:20px;margin:8px 0}.before li{margin:0 0 6px}.before a{color:inherit}.nw{white-space:nowrap}.legend h2{margin-top:36px}.full{list-style:none;padding:0;margin:8px 0 0}.full li{display:flex;gap:10px;align-items:flex-start;margin:0 0 10px;font-size:15px;line-height:1.4}.full .m{flex:none;width:22px;height:20px;line-height:20px;font-size:9px;margin-top:1px}.full .m.na{color:var(--mute);font-weight:700;font-size:16px}.day .al{margin-top:8px}.day .cap{margin-top:6px}
.m{display:block;height:26px;line-height:26px;font-size:11px;text-align:center;border-radius:3px}.m.g{background:#2ea565;color:#06311a}.m.y{background:#f6c344;color:#4a3200}.m.r{background:#d8323f;color:#fff}.m.b{background:#2f86de;color:#06264a}.m.far.g{background:var(--gb);color:var(--g)}.m.far.y{background:var(--yb);color:var(--y)}.m.far.r{background:var(--rb);color:var(--r)}.m.far.b{background:light-dark(#d9e9fb,#13304f);color:light-dark(#1763b3,#6fb2f5)}.x{color:var(--mute);font-weight:700}.gl .past .m{opacity:.35}.src{font-size:13px;color:var(--mute);margin:10px 0 0;max-width:none;white-space:nowrap}.gl .now{box-shadow:inset 2px 0 var(--ink),inset -2px 0 var(--ink)}
.key{color:var(--mute);font-size:14px;margin:10px 0 0;max-width:none}.key .m,.nk{display:inline-block;width:20px;height:18px;line-height:18px;border-radius:3px;font-size:9px}.key>span:not(:first-child){margin-left:12px}.key .x{font-size:18px}.nk{vertical-align:-4px}
@media(max-width:640px){.gl thead td,.gl tbody th{width:58px}.gl tbody th{font-size:13px;padding-right:0}.gl tbody td{padding:3px 0 3px 1px}.gl td.s{border-left:0}.m{font-size:7px;border-radius:2px}.gl thead th{font-size:11px;padding:4px 1px}.wk thead td,.wk tbody th{width:58px}.wk tbody th{line-height:1.2;white-space:normal}.wk thead th{font-size:8px;letter-spacing:-.2px}.moon{width:12px;height:12px}.wk thead tr:first-child th{font-size:12px;letter-spacing:0;line-height:1.25}.wk thead a span{display:block;font-weight:500}.wk td.s{border-left:1px solid var(--line)}.wk .big{display:none}.wk .tiny{display:inline}}"""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{TITLE}</title><meta name="apple-mobile-web-app-title" content="{TITLE}"><link rel="apple-touch-icon" href="apple-touch-icon.png"><link rel="icon" type="image/png" href="icon-192.png"><link rel="manifest" href="manifest.json"><meta name="description" content="{INTRO}"><meta property="og:title" content="{TITLE}"><meta property="og:description" content="{INTRO}"><meta name="robots" content="noindex"><meta name="viewport" content="width=device-width,initial-scale=1"><style>{css}</style></head><body data-at="{E(f['fetched'])}"><main>
<header id="top"><div><h1>Should I go?</h1><p class="intro">{INTRO_HTML}</p></div><ul class="key" aria-label="What the colors mean"><li><span class="m b" aria-hidden="true">{MARK[G]}</span> <span aria-hidden="true">🏂</span><span class="sr">bluebird</span></li><li><span class="m g" aria-hidden="true">{MARK[G]}</span> go</li><li><span class="m y" aria-hidden="true">{MARK[Y]}</span> {aloud("??")}</li><li><span class="m r" aria-hidden="true">{MARK[R]}</span> no</li></ul></header>{src}<p id="old" hidden></p>{warn}
{ahead()}
{top()}
<section class="notes">{note}</section>
{b}
<details class="rules" id="rules"><summary>Criteria</summary><p>The worst color wins. Missing data is never green. In the 7-day table, night (the moon) runs from 8 pm the evening before to 8 am, AM to noon, and PM to 8 pm.</p>{drive(rules["reno"])}{pas(rules["donner"])}{drive(rules["sf"])}
<h3>{E(q["title"])}</h3><div class="scroll"><table>{hd}<tbody>{rose}</tbody></table></div><p>Fresh snow with gusts of {q['blowing_snow']['gust_mph']} mph or more drops an hour one step. Red alerts: {E(', '.join(q['red_alerts']).lower())}. Wind chill and summit wind are shown but do not count.</p></details>
<section class="legend"><h2><b>Legend</b></h2><ul class="full"><li><span class="m b" aria-hidden="true">{MARK[G]}</span><span><b>Bluebird.</b> A go at Mt. Rose with a nearly clear sky and light wind.</span></li><li><span class="m g" aria-hidden="true">{MARK[G]}</span><span><b>Go.</b> Very likely fine: dry roads, or a calm, clear ski day.</span></li><li><span class="m y" aria-hidden="true">{MARK[Y]}</span><span><b>{aloud("??")}</b> Maybe. Could go either way. Think first, and check the details before you head out.</span></li><li><span class="m r" aria-hidden="true">{MARK[R]}</span><span><b>No.</b> Very likely bad: ice, snow, chain controls, or a stormy ski day.</span></li><li><span class="m na" aria-hidden="true">–</span><span><b>Dash.</b> No color for that time. Either it has already passed, or it is outside ski hours (10 am to 4 pm), when the lifts are closed.</span></li></ul></section>
<section class="before"><svg class="warn" viewBox="0 0 32 28" aria-hidden="true"><path d="M16 3.5 29 25.5H3Z" fill="#f6c344" stroke="#f6c344" stroke-width="5" stroke-linejoin="round"/><rect x="14.5" y="9" width="3" height="10" rx="1.5" fill="#4a3200"/><circle cx="16" cy="22.5" r="1.8" fill="#4a3200"/></svg><h2><b>Before you go</b></h2><p>This page is a hobby project, not a forecast. It reads a few public sources about once a day and sums them up in colored boxes, so it can be wrong or out of date. The call is yours. Check the sources yourself, right before you leave:</p><ul><li><b>Weather:</b> National Weather Service for <a href="https://www.weather.gov/rev/">Reno and Tahoe</a> and the <a href="https://www.weather.gov/mtr/">Bay Area</a>.</li><li><b>California roads and I-80 chain controls:</b> <a href="https://quickmap.dot.ca.gov/">Caltrans QuickMap</a>, or call <a href="tel:+18004277623">1-800-427-7623</a>.</li><li><b>Nevada roads, including Mt. Rose Highway:</b> <a href="https://www.nvroads.com/">Nevada 511</a>, or dial 511 in Nevada.</li><li><b>Skiing:</b> the <a href="https://skirose.com/snow-report/">Mt. Rose snow report</a> for lifts and wind holds.</li></ul><p>Mountain weather changes by the hour. In winter, carry chains, and if in doubt, wait.</p></section>
</main><script>function old(){{const p=document.getElementById('old'),h=(Date.now()-Date.parse(document.body.dataset.at))/36e5;if(h>26){{p.hidden=false;p.textContent=`This page is ${{Math.floor(h)}} hours old. The latest run was missed or failed.`}}}}old();
{{const f=(o)=>new Intl.DateTimeFormat('en-CA',{{timeZone:'America/Los_Angeles',...o}}),day=t=>f({{year:'numeric',month:'2-digit',day:'2-digit'}}).format(t);
const mark=()=>{{const now=new Date(),d=day(now),h=+f({{hour:'2-digit',hourCycle:'h23'}}).format(now);for(const t of document.querySelectorAll('.day')){{const x=t.dataset.date,b=t.querySelector('h2 b'),n=Math.round((Date.parse(x)-Date.parse(d))/864e5);const l=['Today','Tomorrow'][n];t.hidden=n<0;b.textContent=l??b.dataset.w;b.nextElementSibling.textContent=(l?b.dataset.w+', ':'')+b.dataset.d;for(const c of t.querySelectorAll('[data-h]')){{const k=n*24-h,a=+c.dataset.h,z=+c.dataset.z;c.classList.toggle('past',k+z<=0);c.classList.toggle('now',z-a===1&&k+a===0)}}}}for(const c of document.querySelectorAll('.wk [data-h]')){{const k=Math.round((Date.parse(c.dataset.date)-Date.parse(d))/864e5)*24-h,a=+c.dataset.h,z=+c.dataset.z;c.classList.toggle('past',k+z<=0);c.classList.toggle('now',k+a<=0&&k+z>0)}}}};mark();setInterval(mark,6e4);{FRESH}}}document.getElementById('how').onclick=()=>{{document.getElementById('rules').open=true}}</script></body></html>"""
def main(a):
    f,H,rules=load(); f["alerts"]=bounded(f["alerts"],datetime.fromisoformat(f["fetched"])); LOG.mkdir(exist_ok=True); C=colors(f,H,rules,remember(H),remember(H,path=LOG/"temps.json",col="Temp °F")); P=C["places"]
    if not all(v["days"] for v in P.values()): print("ERROR no hours to color in the forecast"); return 1
    if a[:1]==["colors"]:
        p=LOG/"runs.jsonl"; prev=[json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []; prev=[x for x in prev if x["at"]!=f["fetched"]]
        (OUT/"colors.json").write_text(json.dumps(C,indent=1)+"\n")
        print("CHECKUP"); [print("-",x) for x in checkup(f,H,C,rules,prev)]
        for n,v in P.items():
            for d in v["days"]: print(n,d["date"],f"from {d['hours'][0]['hour']}h","".join(h["color"][0].upper() for h in d["hours"]),"|",d["nws"],"|",list(dict.fromkeys(re.sub(r"\d+","#",w) for h in d["hours"] for w in h["why"]))[:5])
        print("CAPTIONS wanted for each day below. High and NWS words by place.")
        for d in days_shown(C):
            print("DAY",d,"; ".join(f"{q['short']}: {x.get('high_or_low','')} {x.get('weather','no daytime forecast')}".replace(":  ",": ") for q in rules.values() if isinstance(q,dict) for x in [f["days"].get(f"{q['place']}-{datetime.fromisoformat(d).strftime('%a%d').upper()}-DAY",{})]))
        Q=rules; rules=rules["rose"]; day=lambda n:next(({**d,"hours":shown(d,Q[n])} for d in P[n]["days"] if shown(d,Q[n])),P[n]["days"][0]); reno=day("reno"); C=P["rose"]; cur=H[rules["place"]][0]; prev.append(dict(at=f["fetched"],resort_updated=f["resort_updated"],base=C["base"],first_day=C["days"][0]["date"],first_color=C["days"][0]["color"],reno_day=reno["date"],reno_hours="".join(h["color"][0] for h in reno["hours"]),sf_day=day("sf")["date"],sf_hours="".join(h["color"][0] for h in day("sf")["hours"]),donner_hours="".join(h["color"][0] for h in day("donner")["hours"]),i80_now=P["donner"]["chains"][1] or "none",i80_weather_rule=P["donner"]["weather_now"],hours="".join(h["color"][0] for h in C["days"][0]["hours"]),lodge_wind=cur["Wind mph"],lodge_gust=cur["Gust mph"],summit_wind=H[rules["also_show_wind_from"]][0]["Wind mph"],station=f["stations"].get(rules["station"],{}).get("wind"),station_at=f["stations"].get(rules["station"],{}).get("read_at")))
        p.write_text("".join(json.dumps(x)+"\n" for x in prev)); return 0
    if a[:1]==["page"]:
        rv=None
        if len(a)>1:
            try: rv=json.loads(pathlib.Path(a[1]).read_text())
            except (OSError,ValueError) as x: print("REVIEW REJECTED\n-",x); return 1
            e=check_review(rv,f,C)
            if e: print("REVIEW REJECTED"); [print("-",x) for x in e]; return 1
            with open(LOG/"reviews.jsonl","a") as o: o.write(json.dumps(rv)+"\n")
        doc=render(f,C,rules,rv); (OUT/"index.html").write_text(doc.replace("<body ",f'<body data-v="{hashlib.sha256(doc.encode()).hexdigest()[:12]}" ',1)); print("PAGE BUILT",f["fetched"],"reviewed" if rv else "not reviewed"); return 0
    print(__doc__); return 2
if __name__=="__main__": sys.exit(main(sys.argv[1:]))
