"""Nascent social header (3:1). Usage: python3 make_header.py out.png [width]  (1500 Mastodon, 3000 Bluesky)"""
import math, random, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont
S = 2; W, H = 1500*S, 500*S
random.seed(7)
def hexc(h, a=255): h=h.lstrip('#'); return tuple(int(h[i:i+2],16) for i in (0,2,4))+(a,)
INDIGO, TEAL, TEXT, MUTED = hexc('8b9dff'), hexc('4fe3c1'), hexc('e9ebf1'), hexc('a0a7b5')
def lerp(a,b,t): return tuple(int(a[i]+(b[i]-a[i])*t) for i in range(4))

# background: vertical gradient
img = Image.new('RGBA',(W,H))
d = ImageDraw.Draw(img)
top, bot = hexc('090b10'), hexc('0e1322')
for y in range(H): d.line([(0,y),(W,y)], fill=lerp(top,bot,y/H))

# sun geometry
cx, cy, R = 1135*S, 372*S, 205*S
# glows
glow = Image.new('RGBA',(W,H),(0,0,0,0)); g = ImageDraw.Draw(glow)
g.ellipse([cx-520*S, cy-520*S, cx+520*S, cy+520*S], fill=hexc('4fe3c1',34))
g.ellipse([cx-330*S, cy-330*S, cx+330*S, cy+330*S], fill=hexc('8b9dff',46))
g.ellipse([cx-215*S, cy-215*S, cx+215*S, cy+215*S], fill=hexc('4fe3c1',60))
glow = glow.filter(ImageFilter.GaussianBlur(90*S))
img = Image.alpha_composite(img, glow)

# faint dot grid
dots = Image.new('RGBA',(W,H),(0,0,0,0)); dd = ImageDraw.Draw(dots)
for x in range(0, W, 34*S):
    for y in range(0, H, 34*S):
        dist = math.hypot(x-cx, y-cy)
        a = int(max(0, 70 - dist/(10*S)))
        if a > 4: dd.ellipse([x-1.6*S,y-1.6*S,x+1.6*S,y+1.6*S], fill=(200,210,255,a))
img = Image.alpha_composite(img, dots)

# signal constellation rising from the horizon (left of the sun)
net = Image.new('RGBA',(W,H),(0,0,0,0)); nd = ImageDraw.Draw(net)
nodes = []
for i in range(16):
    x = random.uniform(800, 905)*S; t = (x-800*S)/(105*S)
    y = random.uniform(70, 340)*S
    nodes.append((x,y,t))
for i,(x,y,t) in enumerate(nodes):
    near = sorted(nodes, key=lambda n: math.hypot(n[0]-x,n[1]-y))[1:3]
    for (x2,y2,t2) in near:
        nd.line([(x,y),(x2,y2)], fill=lerp(INDIGO,TEAL,(t+t2)/2)[:3]+(int(40+70*t),), width=int(1.4*S))
for (x,y,t) in nodes:
    r = random.choice([2.2,2.8,3.6])*S
    nd.ellipse([x-r,y-r,x+r,y+r], fill=lerp(INDIGO,TEAL,t)[:3]+(int(110+130*t),))
# (constellation left out: the clean sunrise reads better at small sizes)

# sunrise arc with gradient stroke
arc = Image.new('RGBA',(W,H),(0,0,0,0)); ad = ImageDraw.Draw(arc)
steps = 360; w = 26*S
for i in range(steps):
    a0 = 180 + 180*i/steps; a1 = 180 + 180*(i+1.6)/steps
    ad.arc([cx-R,cy-R,cx+R,cy+R], a0, a1, fill=lerp(INDIGO,TEAL,i/steps), width=w)
for ang in (180, 360):  # round caps
    x = cx + R*math.cos(math.radians(ang)) - (w/2 if ang==180 else -w/2) + (w/2 if ang==180 else -w/2)
for ang,col in ((180,INDIGO),(360,TEAL)):
    x = cx + (R - w/2)*math.cos(math.radians(ang)); y = cy
    ad.ellipse([x-w/2,y-w/2,x+w/2,y+w/2], fill=col)
# rays
for ang,ln in ((270,46),(235,38),(305,38),(205,28),(335,28)):
    rad = math.radians(ang); r0 = R+42*S; r1 = r0+ln*S
    ad.line([(cx+r0*math.cos(rad), cy+r0*math.sin(rad)), (cx+r1*math.cos(rad), cy+r1*math.sin(rad))], fill=TEAL, width=int(11*S))
    for rr in (r0, r1):
        px, py = cx+rr*math.cos(rad), cy+rr*math.sin(rad); ad.ellipse([px-5.5*S,py-5.5*S,px+5.5*S,py+5.5*S], fill=TEAL)
soft = arc.filter(ImageFilter.GaussianBlur(14*S))
img = Image.alpha_composite(img, soft); img = Image.alpha_composite(img, arc)

# horizon line, fading to the left
hz = Image.new('RGBA',(W,H),(0,0,0,0)); hd = ImageDraw.Draw(hz)
x0 = 800*S
for x in range(x0, W, 2):
    t = min(1, (x-x0)/(220*S)); a = int(215*t)
    hd.line([(x,cy+14*S),(x+2,cy+14*S)], fill=TEXT[:3]+(a,), width=int(9*S))
img = Image.alpha_composite(img, hz)

# text
d = ImageDraw.Draw(img)
AV = '/System/Library/Fonts/Avenir Next.ttc'
def font(name, size):
    for i in range(12):
        try:
            f = ImageFont.truetype(AV, size*S, index=i)
            if f.getname()[1] == name: return f
        except Exception: break
    raise SystemExit('font missing '+name)
bold, demi, med = font('Bold',96), font('Demi Bold',33), font('Medium',22)
mono = ImageFont.truetype('/System/Library/Fonts/SFNSMono.ttf', 21*S)
X = 92*S
d.text((X, 78*S), 'Nascent', font=bold, fill=TEXT)
d.text((X, 208*S), 'Emerging tech before it hits the mainstream', font=demi, fill=TEXT)
d.text((X, 258*S), 'Signals from research papers and code, before the news.', font=med, fill=MUTED)
d.text((X, 306*S), 'nascent.today  ·  100+ sources  ·  refreshed every few hours', font=mono, fill=TEAL)

OUT_W = int(sys.argv[2]) if len(sys.argv) > 2 else 1500  # 1500 for Mastodon, 3000 for Bluesky
out = img.convert('RGB').resize((OUT_W, OUT_W // 3), Image.LANCZOS)
out.save(sys.argv[1], optimize=True)
