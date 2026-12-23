import sys,os,re,importlib.metadata as md
from pathlib import Path
site=Path(sys.argv[1]); 
rows=[];tot=0;n=0
for d in md.distributions(path=[str(site)]):
    s=0;c=0
    for f in d.files or []:
        p=(site/f)
        try: s+=p.stat().st_size; c+=1
        except OSError: pass
    rows.append((s,c,d.metadata['Name'],d.version)); tot+=s;n+=c
rows.sort(reverse=True)
print(f"total {tot/1e6:.1f} MB {n} files {len(rows)} packages")
for s,c,a,v in rows[:int(sys.argv[2])]: print(f"{s/1e6:8.2f} {c:6d} {a} {v}")
