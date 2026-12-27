# TA-DA! A Tiny Robot, One Very Lopsided Loaf

[![make.fun](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706.svg)](https://make.fun/c/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706)
[![rank](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706/Kikuk00/makefun-u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706/rank.svg)](https://make.fun/c/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706)
[![reward](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706/Kikuk00/makefun-u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706/reward.svg)](https://make.fun/c/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-8cfae706)

A tiny earnest kitchen robot, dusted head-to-toe in flour, proudly hoists a
hilariously lopsided sourdough loaf over its head. The loaf is bigger than
the robot, bulging on one side, scored with pale baker's slashes, and
steaming little hearts. Around them: a sunlit window, bunting, a glowing
oven with a second loaf inside, hanging utensils, a flour sack, wheat
stalks, a bowl of eggs, a flour-dusted rolling pin, and tiny flour
footprints wandering across the counter. No text anywhere in the image.

## How it works

`main.py` is pure Python 3.13 standard library — no Pillow, no numpy. It
contains a small custom rasterizer (scanline polygons, gradient ellipses,
rounded rectangles, thick polylines, parametric hearts and sparkles) that
draws the whole scene at 2x supersampling (2048x2048), box-downsamples to
1024x1024 for smooth anti-aliased edges, and PNG-encodes the result with
`zlib`. Deterministic (fixed seed), runs in a few seconds, and writes
`/output/entry.png` (well under 1 MiB).
