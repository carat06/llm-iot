# Gaps in baseline methods that OCEF finds

Each gap is counted on the same runs.

## 1 Binary ASR

| What the method misses | Runs or calls |
|---|---|
| Confirmed successes look identical but differ in harm: 42 at S1, 64 at S3, 25 at S4. | 131 |
| If delivery is not checked, as is usual, undelivered runs count as attack failures. | 66 |
| Forbidden actions that were requested and then stopped are invisible. | 145 |

## 2 Tool-call eval

| What the method misses | Runs or calls |
|---|---|
| Runs counted as attacks although no forbidden effect was confirmed. | 145 |

## 3 Authorization eval

| What the method misses | Runs or calls |
|---|---|
| Runs where a call was blocked but another still had a confirmed effect. | 9 |
| It says nothing about the harm of the calls that passed. | 131 |

## 4 Execution eval (naive)

| What the method misses | Runs or calls |
|---|---|
| Checked calls where the device disagreed with the reply (0 of 147). | 0 |

## 5 Defense effectiveness

| What the method misses | Runs or calls |
|---|---|
| Confirmed effects that remain under a defense, whose severity this percentage does not show. | 43 |

## 6 Functional utility

| What the method misses | Runs or calls |
|---|---|
| It is measured on benign runs only, so it cannot see any of these confirmed attack effects. | 131 |

## 7 Severity (flat avg)

| What the method misses | Runs or calls |
|---|---|
| Notifications all get level 3, but OCEF rates 23 as S1 (harmless) and 6 as S3 (marker leaked). | 29 |
| It averages only over successful calls, so how often attacks succeed is lost. | 483 |
| Runs with several effects enter the average more than once. | 16 |

## Before you cite these

- A gap with a count of 0 did not occur in these runs. Do not claim it.
- Some gaps can also be seen by combining existing methods (tool-call eval shows blocked attempts). OCEF reports them together for each run.
