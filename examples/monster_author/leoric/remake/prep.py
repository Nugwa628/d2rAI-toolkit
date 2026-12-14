# Concept front cropped with the weapon masked out, and the head close-up cropped, for the generator.
# Leoric only (mask boxes by hand); `gen/crop.crop_rgba` is the tool.
import os
import sys; sys.path.insert(0,os.environ["TK"])
import numpy as np
from PIL import Image
from assetkit.monster3d.gen.crop import crop_rgba
crop_rgba("../concept/front.png",(0,0,1024,1024),"front_full.png")
im=np.array(Image.open("front_full.png"))
a=im[...,3]
a[455:530,:335]=0; a[530:,:322]=0
a[300:356,215:275]=0; a[408:460,225:272]=0
im[...,3]=a
x=np.nonzero(a.max(0)>0)[0]; y=np.nonzero(a.max(1)>0)[0]
pad=20
c=im[max(0,y[0]-pad):y[-1]+pad, max(0,x[0]-pad):x[-1]+pad]
Image.fromarray(c).save("body_rgba.png"); print(c.shape)
crop_rgba("../closeups/head.png",(0,0,1024,1024),"head_rgba.png")
bg=Image.new("RGBA",Image.open("body_rgba.png").size,(255,0,255,255)); bg.alpha_composite(Image.open("body_rgba.png")); bg.save("body_check.png")
from scipy import ndimage
im=np.array(Image.open("body_rgba.png")).astype(np.int32)
bgc=np.array([205,205,207])
d=np.linalg.norm(im[...,:3]-np.median(im[:5,:5,:3].reshape(-1,3),0),axis=2)
src=np.asarray(Image.open("../concept/front.png").convert("RGB")).astype(float)
bg=np.median(src[:8,:8].reshape(-1,3),0)
d=np.linalg.norm(im[...,:3]-bg,axis=2)
m=(im[...,3]>0)&(d>30)
lab,n=ndimage.label(m); m=lab==np.argmax(ndimage.sum(m,lab,range(1,n+1)))+1
m=ndimage.binary_opening(m,iterations=2)
lab,n=ndimage.label(m); m=lab==np.argmax(ndimage.sum(m,lab,range(1,n+1)))+1
im[...,3]=np.where(m,im[...,3],0)
Image.fromarray(im.astype(np.uint8)).save("body_rgba.png")
bg=Image.new("RGBA",(im.shape[1],im.shape[0]),(255,0,255,255)); bg.alpha_composite(Image.open("body_rgba.png")); bg.save("body_check.png")
