# Gap-Filling & Starter Projects

When a JD's key requirement isn't in the applicant's master bank, the resume may still get the keyword (flagged), and the applicant closes the gap afterwards. This file says where gap keywords may go, and how to write the small "starter project" that turns a missing language or technology into something they have actually built. (In BANK-ONLY MODE none of this applies: nothing without bank evidence is added.)

## Where each kind of keyword goes

| Evidence in the bank | Where it can appear |
|---|---|
| Core skill with a bullet behind it | Experience/project bullets, summary, skills |
| Working-knowledge skill (bank Section 7) | Skills line; summary skill list if the JD centers on it; a starter project if the JD explicitly requires it and no bank project uses it |
| Not in the bank at all | Skills line, and a starter project when it is a language, framework, or tool that can be shown in a small project |

Never put a gap keyword into a job's bullets, and never add invented metrics, users, dates, or outcomes anywhere. Employment history is checked in background checks and reference calls; skills lines and personal projects are the honest place for things the applicant is still building.

Every gap keyword goes on the **"Added without bank evidence"** list in the final reply, so the applicant knows exactly what to learn, build, or verify before sending the resume.

## When to write a starter project

Write one when **all** of these hold:
- The JD explicitly names the language or technology as required or strongly preferred (e.g., "proficiency in C/C++", "experience with Kubernetes").
- No project in the bank uses it.
- It can be demonstrated in a small, self-contained project (a language, framework, library, database, or DevOps tool; not "5 years of experience" or a domain like "healthcare compliance").

At most **two** starter projects per resume. When a JD asks for "C/C++" or both languages together, one C++ starter project covers both; write a separate C project only when the JD stresses C specifically (embedded, kernel, firmware). If more gaps qualify, pick the highest-weight ones and list the rest as learning suggestions.

## What a starter project must be

- **Simple and finishable in a weekend:** roughly 150–400 lines, standard library first, no exotic dependencies.
- **Real and working:** write the full code, a `README.md` (what it does, how to build/run/test, design notes, ideas to extend), a build file (`Makefile` for C/C++, `requirements.txt` for Python, `go.mod`, `pom.xml`, etc.), and at least a few tests or a test script. Build and run it in the container before delivering; fix anything that fails.
- **Relevant to the applicant's story:** connect it to work they already do (from the bank) so it is easy to talk about in an interview.
- **Named for the resume:** a clear name plus a short descriptor, e.g. "DocDiff -- C++ Document Comparison CLI".

Deliver it as a zip next to the resume, named `<project-name>-starter.zip`, alongside the resume and cover letter.

## How it appears on the resume

- Projects section, using the normal project macro, with the real stack (e.g. `C++17, STL, Make`).
- 1–2 bullets describing **exactly what the delivered code does** (features, data structures, algorithms, tests). No metrics, user counts, or performance numbers until the applicant measures them.
- In the `.tex`, put a comment directly above the entry: `% STARTER PROJECT: build, test, and push to GitHub before sending this resume`.
- On the one-page Trevor format, the starter project replaces the least JD-relevant project rather than adding length.

## Idea bank (adapt to the JD)

| Gap | Starter project idea |
|---|---|
| C | `logscan`: CLI that parses log files, counts levels/errors per hour with a hash table, and prints a report; tests via a shell script |
| C++ | `DocDiff`: CLI comparing two text documents line by line with an LCS diff, plus an LRU cache class; STL, unit tests with asserts. A finished version is in `assets/example_starter_cpp_docdiff/` (use it as the quality bar, or reuse it when a JD needs C++) |
| C/C++ systems | Thread-safe bounded queue with producer/consumer demo (std::thread, mutex, condition_variable) |
| Go | Small REST service for document metadata with net/http, JSON, in-memory store, and table-driven tests |
| Rust | CSV validator CLI with serde, typed records, and error reporting |
| Kotlin / Android | Single-screen app listing items from a JSON file with RecyclerView |
| Kubernetes | Deploy a small API + PostgreSQL to minikube with Deployment, Service, ConfigMap, and Secret manifests |
| Terraform | Provision an S3 bucket + IAM role + Lambda for a document-upload trigger |
| Spark / PySpark | Batch job aggregating a public dataset (e.g. job postings) by category and city |
| Kafka | Producer/consumer pair streaming job postings into PostgreSQL |
| GraphQL | GraphQL endpoint over a small catalog (books, products) |
| PyTorch | A small text or image classifier with a training script and an evaluation report |

## After the applicant builds it

Remind them to push it to GitHub, measure anything worth a number, and add the project (with real facts) to their master bank, so later resumes can treat it as core evidence.
