"""kNN recall/latency optimizer.

Point it at a vector index. It measures a space-filling sample of kNN parameters
against exhaustive ground truth, fits regression surfaces for recall and latency,
optimizes on them, then verifies the winners by measuring them. Recommendations
are always measured, never predicted.

This was a standalone FastAPI service; it is now a package the API mounts, and
`routers/optimizer.py` is the only thing that should import it. `MATH.md` covers
the regression and acquisition maths, `README.md` the operational side.

Nothing heavy is imported here on purpose. `optimize` pulls in numpy, scipy and
scikit-learn, which is several seconds of import the other routes should not pay
for, so the router imports the submodules it needs directly.
"""
