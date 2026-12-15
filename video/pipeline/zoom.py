#!/usr/bin/env python3
"""zoom.py marks.json -> ffmpeg -vf string with eased zoom-ins (post-production, no page zoom).
Targets are (mark_prefix, cx, cy, zoom) in 1600x900 page coords."""
import json,sys
S=1.2; OFF=0.3; R=0.6
T=[("review",1000,470,1.5),("guides",700,600,1.4),("tpl",700,740,1.5),("term",520,300,1.35)]
m=dict(json.load(open(sys.argv[1])))
ws=[]
for k,cx,cy,z in T:
    if k+"_a" in m and k+"_b" in m:
        a=m[k+"_a"]+OFF+0.3; b=m[k+"_b"]+OFF
        w=f"(clip((on/30-{a:.2f})/{R},0,1)*(1-clip((on/30-{b:.2f})/{R},0,1)))"
        ws.append(f"(({w})*({w})*(3-2*({w})))" ,) if False else ws.append((w,cx*S,cy*S,z))
def sm(w): return f"({w}*{w}*(3-2*{w}))"
Z="(1"+"".join(f"+{z-1:.3f}*{sm(w)}" for w,_,_,z in ws)+")"
CX="(960"+"".join(f"+{cx-960:.1f}*{sm(w)}" for w,cx,_,_ in ws)+")"
CY="(540"+"".join(f"+{cy-540:.1f}*{sm(w)}" for w,_,cy,_ in ws)+")"
# source scaled to 3840x2160 first; zoompan x,y are top-left in that space
print(f"scale=3840:2160:flags=bicubic,zoompan=z='{Z}':x='clip(2*{CX}-iw/zoom/2,0,iw-iw/zoom)':y='clip(2*{CY}-ih/zoom/2,0,ih-ih/zoom)':d=1:s=1920x1080:fps=30")
