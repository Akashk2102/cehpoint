# Recall with and without decay and consolidation

160 questions with known answers about 20 invented people and 597 events. Each person has 1, 5 or 20 past sessions. Made from `day2_comparison.json`, measured 2026-12-29.

## By number of sessions

Both columns use newer-fact precedence and the same score weights. The only difference is whether the decay and consolidation jobs have run.

### Right memory first

| Sessions | Without the jobs | With the jobs | Difference |
| --- | --- | --- | --- |
| 1 | 87.5% (49 of 56) | 87.5% (49 of 56) | same |
| 5 | 73.2% (41 of 56) | 73.2% (41 of 56) | same |
| 20 | 70.8% (34 of 48) | 66.7% (32 of 48) | -2 questions |
| All | 77.5% (124 of 160) | 76.2% (122 of 160) | -2 questions |

### Right memory in the top five

| Sessions | Without the jobs | With the jobs | Difference |
| --- | --- | --- | --- |
| 1 | 100.0% (56 of 56) | 100.0% (56 of 56) | same |
| 5 | 98.2% (55 of 56) | 98.2% (55 of 56) | same |
| 20 | 91.7% (44 of 48) | 87.5% (42 of 48) | -2 questions |
| All | 96.9% (155 of 160) | 95.6% (153 of 160) | -2 questions |

### Current fact above the old one

| Sessions | Without the jobs | With the jobs | Difference |
| --- | --- | --- | --- |
| 1 | no changed facts | no changed facts | - |
| 5 | 100.0% (35 of 35) | 100.0% (35 of 35) | same |
| 20 | 100.0% (30 of 30) | 100.0% (30 of 30) | same |
| All | 100.0% (65 of 65) | 100.0% (65 of 65) | same |

Distinct memories went from 597 to 435.

## Right memory first, at every stage

| Stage | 1 session | 5 sessions | 20 sessions | All |
| --- | --- | --- | --- | --- |
| Day 1 rules | 89.3% (50 of 56) | 58.9% (33 of 56) | 56.2% (27 of 48) | 68.8% (110 of 160) |
| + newer facts replace older | 87.5% (49 of 56) | 73.2% (41 of 56) | 70.8% (34 of 48) | 77.5% (124 of 160) |
| + decay | 87.5% (49 of 56) | 73.2% (41 of 56) | 66.7% (32 of 48) | 76.2% (122 of 160) |
| + consolidation | 87.5% (49 of 56) | 73.2% (41 of 56) | 66.7% (32 of 48) | 76.2% (122 of 160) |

The groups are small, so a single question moves a figure by about two points.
