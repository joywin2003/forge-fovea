"""Vendored measurement engine, copied from the benchmark tree.

``kibana_benchmark.py`` and ``tuner.py`` are the tested originals from the
benchmark work: mapping introspection, probe-vector collection, and exhaustive
``script_score`` ground truth with its disk cache. They are copied in verbatim
rather than rewritten so this package stays runnable from a fresh clone of
``src/`` alone, and so the measurement code keeps matching the code the
benchmark numbers were produced with.

The only edit made to either file is the import of ``index_path`` in
``tuner.py``, which is relative here because these are now package modules
rather than two scripts sharing a directory on ``sys.path``.

The data files beside them are part of the same copy: ``benchmark_examples.csv``
(ESCI product rows, prompting context for query generation),
``indexed_query_embeddings.npz`` (the saved probe vectors ``tuner`` falls back
to), and ``ground_truth_cache/`` (exact top-k per probe, so a repeat run skips
the expensive scan). The 2.4 GB corpus embeddings are deliberately not copied:
nothing on this path reads them.
"""
