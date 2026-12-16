# Meow Meow — AI Evaluation Results

- **Mode:** Scripted Mock LLM (deterministic offline verification)
- **Questions:** 10
- **Tool selection accuracy:** 10/10
- **Answer accuracy:** 10/10
- **Total unsupported ID claims:** 0

| ID | Question | Tools Used | Correct Tool Selection | Answer Correct | Citation Accuracy | Unsupported Claims |
| --- | --- | --- | --- | --- | --- | --- |
| Q1 | Find entity details for R. Sharma. | `search_entities` | Yes | Yes | 100% | 0 |
| Q2 | Find entity details for Ananya Verma. | `search_entities` | Yes | Yes | 100% | 0 |
| Q3 | Which person owns account ACC-101? | `search_entities, get_neighbors` | Yes | Yes | 100% | 0 |
| Q4 | Which person owns account ACC-109? | `search_entities, get_neighbors` | Yes | Yes | 100% | 0 |
| Q5 | Find the shortest path between R. Sharma (PER-001) and Neha Kapoor (PER-009). | `find_path` | Yes | Yes | 100% | 0 |
| Q6 | Which investigations reference Vikram Nair (PER-007)? | `find_cross_investigation_links` | Yes | Yes | 100% | 0 |
| Q7 | Identify any unusually large transaction amount anomaly. | `run_anomaly_scan` | Yes | Yes | 100% | 0 |
| Q8 | Identify any repeated round-amount transfer burst anomaly. | `run_anomaly_scan` | Yes | Yes | 100% | 0 |
| Q9 | Find entity details for Zorblax Quasar. | `search_entities` | Yes | Yes | 100% | 0 |
| Q10 | Find entity details for account ACC-999999. | `search_entities` | Yes | Yes | 100% | 0 |
