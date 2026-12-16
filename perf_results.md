# Meow Meow — Performance Benchmark Results

Measured on local Windows Python environment using synthetic transaction CSVs (SQLite WAL mode, NetworkX `MultiDiGraph`).

| Records | Import Time | SQLite Query Time | Graph Build Time | BFS Traversal (depth 3) | Peak Memory |
| --- | --- | --- | --- | --- | --- |
| 1,000 | 0.081s | 0.005s (1,000 rows) | 0.010s | 0.0006s (4 nodes) | 0.8 MB |
| 10,000 | 0.572s | 0.027s (10,000 rows) | 0.086s | 0.0005s (7 nodes) | 7.2 MB |
| 50,000 | 3.004s | 0.133s (50,000 rows) | 0.450s | 0.0007s (7 nodes) | 36.0 MB |
