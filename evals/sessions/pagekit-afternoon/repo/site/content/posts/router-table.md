---
title: Building a router table
date: 2024-05-02
tags: [woodwork, Python]
---
The router table is a sheet of birch ply on the old bench's trestles, with the router hung under a phenolic plate.

The fence needed offsets for every bit I own, so I wrote a short script to work them out from the bit diameters:

```python
for name, diameter in bits.items():
    print(f"{name}: {diameter / 2:.1f} mm")
```

It saves a test cut each time I change bits.
