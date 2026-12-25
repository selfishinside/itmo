"""Reproduce the 3-class RSCD subset from the Hugging Face mirror."""
import csv
import hashlib
import io
import json
import random
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://huggingface.co/datasets/rezzzq/RSCD-1million"
API = "https://huggingface.co/api/datasets/rezzzq/RSCD-1million/tree/main/"
CLASSES = ["dry", "wet", "snow"]
SEED = 42

def read(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url,timeout=40) as response:
                return response.read(),response.headers
        except Exception:
            if attempt==2: raise
            time.sleep(1.5*(attempt+1))

def list_page(folder, pages=1):
    url=API+urllib.parse.quote(folder,safe="/")+"?limit=1000"
    paths=[]
    for _ in range(pages):
        data, headers=read(url)
        paths.extend(x["path"] for x in json.loads(data) if x["type"]=="file" and x["path"].endswith(".jpg"))
        link=headers.get("Link","")
        if not link: break
        url=link.split(">",1)[0].lstrip("<")
    return paths

def classify(path):
    name=Path(path).name
    if "-dry-asphalt-" in name: return "dry"
    if "-wet-asphalt-" in name: return "wet"
    if "fresh_snow" in name or "fresh-snow" in name: return "snow"
    return None

def minute(path):
    return Path(path).name[:12]

def choose(paths,label,n,used,rng):
    candidates=list({p for p in paths if classify(p)==label})
    candidates.sort();rng.shuffle(candidates)
    out=[]
    for p in candidates:
        m=minute(p)
        if m in used: continue
        used.add(m);out.append(p)
        if len(out)==n:break
    if len(out)<n:raise RuntimeError(f"Only {len(out)} eligible paths for {label}, need {n}")
    return out

def make_manifest():
    train_folders=[f"train/{s}_asphalt_{t}" for s in ("dry","wet") for t in ("smooth","slight","severe")]+["train/fresh_snow"]
    folders=["test_50k","vali_20k"]+train_folders
    with ThreadPoolExecutor(5) as pool:
        listed=list(pool.map(lambda f:list_page(f,2 if f.startswith("train") else 1),folders))
    all_paths=dict(zip(folders,listed))
    rng=random.Random(SEED);used=set();rows=[]
    def add(split,label,paths):
        folder=("test" if split=="test" else "dataset")+"/"+label
        for path in paths:
            rows.append(dict(path=f"{folder}/{Path(path).name}",split=split,label=CLASSES.index(label),class_name=label,source=path))
    for split,folder,count in [("test","test_50k",20),("val","vali_20k",25)]:
        for label in CLASSES:add(split,label,choose(all_paths[folder],label,count,used,rng))
    for label in ("dry","wet"):
        for subtype in ("smooth","slight","severe"):
            folder=f"train/{label}_asphalt_{subtype}"
            add("train",label,choose(all_paths[folder],label,35,used,rng))
    add("train","snow",choose(all_paths["train/fresh_snow"],"snow",105,used,rng))
    return rows

def download(row):
    path=ROOT/row["path"]
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        data,_=read(REPO+"/resolve/main/"+urllib.parse.quote(row["source"],safe="/"))
        with Image.open(io.BytesIO(data)) as img:
            # Preserve the road texture at 192x192, reduce the archive footprint.
            img=ImageOps.fit(ImageOps.exif_transpose(img).convert("RGB"),(192,192),Image.Resampling.LANCZOS)
            img.save(path,quality=65,optimize=True)
    row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
    return row

def main():
    (ROOT/"tables").mkdir(exist_ok=True)
    plan=ROOT/"tables/download_plan.csv"
    if plan.exists():
        with plan.open(encoding="utf-8") as f: rows=list(csv.DictReader(f))
    else:
        rows=make_manifest()
        with plan.open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    print(f"Downloading {len(rows)} selected real road patches...",flush=True)
    with ThreadPoolExecutor(18) as pool:
        for i,row in enumerate(pool.map(download,rows),1):
            if i%30==0:print(f"{i}/{len(rows)}",flush=True)
    assert len({r["sha256"] for r in rows})==len(rows),"Duplicate processed image"
    assert len({minute(r["source"]) for r in rows})==len(rows),"Duplicate capture minute"
    for filename,collection in [("split.csv",rows),("test_labels.csv",[r for r in rows if r["split"]=="test"])]:
        with (ROOT/"tables"/filename).open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(collection)
    print("Done",flush=True)

if __name__=="__main__":
    main()
