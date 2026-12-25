"""CNN transfer learning: classify dry, wet and snowy road surfaces."""
import argparse
import csv
import json
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageOps
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader, TensorDataset
from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
TABLES, FIGURES, MODELS = (ROOT / p for p in ("tables", "figures", "models"))
NAMES = ["dry", "wet", "snow"]
SEED = 42

class Photos(Dataset):
    def __init__(self, rows, transform):
        self.rows = rows
        self.transform = transform

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        with Image.open(ROOT / row["path"]) as img:
            x = self.transform(ImageOps.exif_transpose(img).convert("RGB"))
        return x, int(row["label"])

def backbone():
    torch.hub.set_dir(str(ROOT/".cache"))
    weights = MobileNet_V2_Weights.IMAGENET1K_V1
    network = mobilenet_v2(weights=weights)
    network.classifier = nn.Identity()
    network.requires_grad_(False)
    network.eval()
    return network, weights.transforms()

@torch.inference_mode()
def extract(network, transform, rows):
    ds = Photos(rows, transform)
    loader = DataLoader(ds, batch_size=32, shuffle=False, num_workers=0)
    xs, ys = [], []
    for x, y in loader:
        xs.append(network(x).clone())
        ys.append(y)
    # Returned tensor created outside inference mode by caller before training.
    return torch.cat(xs), torch.cat(ys)

def metrics(head, x, y, criterion):
    head.eval()
    with torch.no_grad():
        logits = head(x)
        pred = logits.argmax(1)
        return {"loss":criterion(logits,y).item(),"accuracy":(pred==y).float().mean().item(),
                "correct":int((pred==y).sum()),"n":len(y)}

def load_rows():
    with (TABLES/"split.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))

def save_csv(path, rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)

def train(network, transform, rows, epochs):
    random.seed(SEED);np.random.seed(SEED);torch.manual_seed(SEED)
    by_split = {name:[r for r in rows if r["split"]==name] for name in ("train","val")}
    print("Extracting CNN features for train and validation...",flush=True)
    tx,ty=extract(network,transform,by_split["train"])
    vx,vy=extract(network,transform,by_split["val"])
    # clone outside inference mode so autograd can save classifier inputs
    tx,ty,vx,vy=tx.clone(),ty.clone(),vx.clone(),vy.clone()
    assert tx.shape[1]==1280
    loader=DataLoader(TensorDataset(tx,ty),batch_size=32,shuffle=True,
                      generator=torch.Generator().manual_seed(SEED))
    head=nn.Linear(1280,3)
    criterion=nn.CrossEntropyLoss()
    optimizer=torch.optim.Adam(head.parameters(),lr=0.001,weight_decay=1e-4)
    best=float("inf");history=[]
    for epoch in range(1,epochs+1):
        head.train()
        for x,y in loader:
            optimizer.zero_grad(); loss=criterion(head(x),y);loss.backward();optimizer.step()
        tr=metrics(head,tx,ty,criterion);val=metrics(head,vx,vy,criterion)
        row={"epoch":epoch,**{f"train_{k}":v for k,v in tr.items()},
             **{f"val_{k}":v for k,v in val.items()}}
        history.append(row)
        print(f"Epoch {epoch:02}: train {tr['loss']:.5f} {tr['accuracy']:.2%}, val {val['loss']:.5f} {val['accuracy']:.2%}",flush=True)
        if val["loss"]<best:
            best=val["loss"];best_row=row
            torch.save(head.state_dict(),MODELS/"road_head.pt")
    save_csv(TABLES/"history.csv",history)
    (TABLES/"training.json").write_text(json.dumps({"best":best_row,"first":history[0],"last":history[-1],
         "epochs":epochs,"parameters":sum(p.numel() for p in head.parameters())},indent=2))
    fig,ax=plt.subplots(1,2,figsize=(10,4))
    for a,key,title in zip(ax,("loss","accuracy"),("Cross-entropy loss","Accuracy")):
        for split in ("train","val"):
            a.plot([r["epoch"] for r in history],[r[f"{split}_{key}"] for r in history],label=split)
        a.axvline(best_row["epoch"],ls="--",color="gray",label="best epoch")
        a.set_xlabel("Epoch");a.set_title(title);a.grid(alpha=.22);a.legend()
    fig.tight_layout();fig.savefig(FIGURES/"learning.png",dpi=135);plt.close(fig)

def get_head():
    head=nn.Linear(1280,3)
    head.load_state_dict(torch.load(MODELS/"road_head.pt",map_location="cpu",weights_only=True))
    head.eval()
    return head

def test(network, transform, rows):
    rows=[r for r in rows if r["split"]=="test"]
    print("Extracting test features after selecting the checkpoint...",flush=True)
    x,y=extract(network,transform,rows)
    head=get_head()
    with torch.inference_mode():
        logits=head(x);conf,pred=logits.softmax(1).max(1)
        loss=nn.functional.cross_entropy(logits,y).item()
    pred,conf,y=pred.numpy(),conf.numpy(),y.numpy()
    report=[]
    for row,t,p,c in zip(rows,y,pred,conf):
        report.append({"path":row["path"],"label":NAMES[t],"prediction":NAMES[p],
                       "confidence":float(c),"correct":bool(t==p)})
    save_csv(TABLES/"test_predictions.csv",report)
    matrix=np.zeros((3,3),dtype=int)
    for t,p in zip(y,pred):matrix[t,p]+=1
    result={"n":len(y),"correct":int((y==pred).sum()),"accuracy":float((y==pred).mean()),
            "loss":loss,"matrix":matrix.tolist()}
    (TABLES/"test.json").write_text(json.dumps(result,indent=2))
    fig,ax=plt.subplots(figsize=(4.8,4))
    im=ax.imshow(matrix,cmap="Blues",vmin=0)
    for i in range(3):
        for j in range(3):
            ax.text(j,i,matrix[i,j],ha="center",va="center",color="white" if matrix[i,j]>15 else "black",fontsize=13)
    ax.set(xticks=range(3),yticks=range(3),xticklabels=NAMES,yticklabels=NAMES,xlabel="Predicted",ylabel="Actual",title="Test confusion matrix")
    fig.colorbar(im,ax=ax);fig.tight_layout();fig.savefig(FIGURES/"confusion.png",dpi=140);plt.close(fig)
    # Visible true and predicted labels on selected test images, include mistakes.
    ids=[]
    for c in range(3):
        group=np.flatnonzero(y==c)
        wrong=list(group[pred[group]!=c])[:2]
        correct=list(group[pred[group]==c])
        ids.extend(wrong+correct[:5-len(wrong)])
    fig,axes=plt.subplots(3,5,figsize=(10,6.6))
    for ax,i in zip(axes.flat,ids):
        with Image.open(ROOT/rows[i]["path"]) as im:
            ax.imshow(im)
        ax.set_title(f"{NAMES[y[i]]} → {NAMES[pred[i]]}",fontsize=8,
                     color="forestgreen" if y[i]==pred[i] else "crimson")
        ax.axis("off")
    fig.tight_layout();fig.savefig(FIGURES/"examples.jpg",dpi=100,pil_kwargs={"quality":76});plt.close(fig)
    print(f"Test: {result['correct']}/{result['n']}, accuracy={result['accuracy']:.2%}, loss={loss:.5f}")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--epochs",type=int,default=20)
    parser.add_argument("--test-only",action="store_true")
    parser.add_argument("--image",type=Path)
    args=parser.parse_args()
    if args.epochs<1: parser.error("epochs must be positive")
    torch.set_num_threads(4)
    network,transform=backbone()
    if args.image:
        head=get_head()
        with Image.open(args.image) as image,torch.inference_mode():
            image=ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"),(192,192),Image.Resampling.LANCZOS)
            probs=head(network(transform(image)[None])).softmax(1)[0]
            conf,idx=probs.max(0)
        print(f"{NAMES[idx.item()]}: {conf.item():.2%}")
        return
    rows=load_rows()
    if not args.test_only: train(network,transform,rows,args.epochs)
    test(network,transform,rows)

if __name__=="__main__":
    main()
