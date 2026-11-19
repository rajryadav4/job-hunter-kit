#!/usr/bin/env python3
"""Estimate an ATS match score for one or more resumes against a job description.

Usage:
    python ats_score.py --jd jd.txt --keywords keywords.json --resume out.pdf [--resume old.txt ...]
    python ats_score.py --jd jd.txt --resume out.pdf            # lexicon-only fallback
    add --json to get machine-readable output

keywords.json (written by Claude after reading the JD):
{
  "job_title": "Software Engineer Intern",
  "required":  ["Python", {"term": "REST APIs", "aliases": ["RESTful", "REST API"]}],
  "preferred": ["Docker", "AWS"],
  "soft":      ["communication", {"term": "leadership", "aliases": ["led", "lead"]}]
}

Scoring (mirrors how Jobscan-style ATS checkers weight things):
  keyword score = weighted share of JD keywords found  (required x3, preferred x2, soft/other x1)
  format score  = contact info, standard headings, job-title match, text extractable, <= 2 pages
  ATS score     = 0.80 * keyword score + 0.20 * format score
Terms the built-in lexicon finds in the JD but that are missing from keywords.json are
added as "other" (weight 1) so nothing obvious slips through.
"""
import argparse
import json
import re
import sys
from pathlib import Path

LEXICON = [
    # languages
    "Python", "Java", "C#", "C++", "C", "JavaScript", "TypeScript", "SQL", "Go", "Golang", "Rust",
    "Kotlin", "Swift", "Scala", "R", "Ruby", "PHP", "Bash", "Shell", "PowerShell", "HTML", "CSS",
    # backend / web
    ".NET", ".NET Core", "ASP.NET", "Entity Framework", "LINQ", "Spring", "Spring Boot", "Node.js",
    "Express", "Django", "Flask", "FastAPI", "React", "Angular", "Vue", "Next.js", "Redux",
    "REST", "REST APIs", "RESTful", "GraphQL", "gRPC", "Microservices", "API", "APIs", "Web API",
    "JWT", "OAuth", "Authentication", "Authorization", "RBAC", "WebSocket", "full-stack", "backend",
    "frontend", "CRUD", "MVC", "OOP", "object-oriented", "design patterns", "Repository Pattern",
    "asynchronous", "multithreading", "concurrency", "data structures", "algorithms", "system design",
    "distributed systems", "scalability", "performance", "unit testing", "integration testing",
    "testing", "debugging", "TDD", "code review", "code reviews",
    # data
    "ETL", "ELT", "data pipelines", "data pipeline", "data modeling", "data warehouse", "data lake",
    "data validation", "data cleaning", "data quality", "data analysis", "data visualization",
    "dashboards", "Excel", "Power BI", "Tableau", "Looker", "pandas", "NumPy", "Matplotlib",
    "Spark", "PySpark", "Hadoop", "Kafka", "Airflow", "dbt", "Snowflake", "Databricks", "BigQuery",
    "Redshift", "statistics", "A/B testing", "reporting",
    # databases
    "PostgreSQL", "MySQL", "SQL Server", "Oracle", "MongoDB", "Redis", "DynamoDB", "Cassandra",
    "SQLite", "NoSQL", "relational databases", "Firebase", "Elasticsearch", "pgvector", "Neo4j",
    "Qdrant", "vector database", "vector search",
    # AI/ML
    "Machine Learning", "Deep Learning", "NLP", "natural language processing", "computer vision",
    "TensorFlow", "Keras", "PyTorch", "scikit-learn", "XGBoost", "LLM", "LLMs", "large language models",
    "generative AI", "GenAI", "RAG", "retrieval-augmented generation", "embeddings",
    "prompt engineering", "fine-tuning", "transformers", "Hugging Face", "LangChain", "agents",
    "MLOps", "model deployment", "classification", "regression", "anomaly detection",
    "semantic search", "Ollama", "OpenAI", "Azure OpenAI", "AI-assisted development", "GitHub Copilot",
    # cloud/devops
    "AWS", "Azure", "GCP", "Google Cloud", "EC2", "S3", "Lambda", "RDS", "Elastic Beanstalk",
    "CloudFormation", "Azure DevOps", "Azure Functions", "App Service", "Blob Storage",
    "Docker", "Kubernetes", "Terraform", "Ansible", "Jenkins", "GitHub Actions", "CI/CD",
    "DevOps", "Linux", "Unix", "serverless", "cloud", "monitoring", "observability", "logging",
    "Git", "GitHub", "Jira", "Postman", "Swagger", "Visual Studio", "VS Code",
    # automation / process
    "automation", "RPA", "Power Automate", "scripting", "workflow automation", "Agile", "Scrum",
    "SDLC", "documentation", "technical documentation", "troubleshooting", "migration",
    # soft skills
    "communication", "collaboration", "teamwork", "leadership", "mentoring", "ownership",
    "problem-solving", "problem solving", "analytical", "cross-functional", "stakeholders",
    "time management", "attention to detail", "self-motivated", "customer", "initiative",
]

SOFT = {"communication", "collaboration", "teamwork", "leadership", "mentoring", "ownership",
        "problem-solving", "problem solving", "analytical", "cross-functional", "stakeholders",
        "time management", "attention to detail", "self-motivated", "customer", "initiative"}

# Built-in equivalences so "Postgres" matches "PostgreSQL" etc.
ALIASES = {
    "postgresql": ["postgres"], "javascript": ["js"], "typescript": ["ts"],
    "rest apis": ["rest api", "restful", "rest"], "restful": ["rest api", "rest apis", "rest"],
    "rest": ["restful", "rest api", "rest apis"],
    "ci/cd": ["ci cd", "continuous integration", "continuous delivery", "continuous deployment"],
    "machine learning": ["ml"], "natural language processing": ["nlp"], "nlp": ["natural language processing"],
    "llm": ["llms", "large language model", "large language models"], "llms": ["llm", "large language models"],
    "large language models": ["llm", "llms"], "generative ai": ["genai", "gen ai"],
    "rag": ["retrieval augmented generation", "retrieval-augmented generation"],
    "gcp": ["google cloud"], "aws": ["amazon web services"], "azure": ["microsoft azure"],
    "sql server": ["microsoft sql server", "mssql"], "oop": ["object oriented", "object-oriented programming"],
    "object-oriented": ["oop", "object oriented"], "golang": ["go"], ".net": [".net framework", ".net core", "dotnet"],
    "react": ["react.js", "reactjs"], "node.js": ["nodejs", "node"], "code review": ["code reviews"],
    "problem-solving": ["problem solving", "solve problems"], "problem solving": ["problem-solving"],
    "teamwork": ["team", "collaborat"], "collaboration": ["collaborat"], "leadership": ["led ", "lead ", "captain"],
    "mentoring": ["mentor"], "api": ["apis", "rest api"], "apis": ["api", "rest api"],
    "unix": ["linux"], "full-stack": ["full stack", "fullstack"], "data pipelines": ["data pipeline", "etl pipeline"],
    "data pipeline": ["data pipelines", "etl pipeline"], "dashboards": ["dashboard"],
    "kubernetes": ["k8s"], "keras": ["tensorflow/keras"], "tensorflow": ["tensorflow/keras"],
}


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        import pdfplumber
        with pdfplumber.open(path) as doc:
            return "\n".join((p.extract_text() or "") for p in doc.pages)
    txt = path.read_text(errors="ignore")
    if path.suffix.lower() == ".tex":
        txt = re.sub(r"(?m)^\s*%.*$", "", txt)
        txt = txt.replace("\\&", "&").replace("\\#", "#").replace("\\%", "%")
        txt = re.sub(r"\\[a-zA-Z]+\*?", " ", txt).replace("{", " ").replace("}", " ")
    return txt


def page_count(path: Path):
    if path.suffix.lower() != ".pdf":
        return None
    import pdfplumber
    with pdfplumber.open(path) as doc:
        return len(doc.pages)


def normalize(s: str) -> str:
    s = s.lower().replace("–", "-").replace("—", "-")
    s = re.sub(r"(?<=\w)-(?=\w)", " ", s)  # real-time == real time
    return " " + re.sub(r"\s+", " ", s) + " "


def term_regex(term: str):
    t = normalize(term).strip()
    esc = re.escape(t).replace(r"\ ", r"\s+")
    return re.compile(r"(?<![a-z0-9+#])" + esc + r"(?:s|es)?(?![a-z0-9+#])")


def contains(text_n: str, term: str, extra_aliases=()):
    variants = [term, *extra_aliases, *ALIASES.get(term.lower(), [])]
    for v in variants:
        if v.endswith(" ") or v.endswith("collaborat") or v == "mentor":  # stem-style alias
            if normalize(v).strip() in text_n:
                return True
            continue
        if term_regex(v).search(text_n):
            return True
    return False


def load_keywords(kw_path, jd_text):
    groups = {"required": [], "preferred": [], "soft": [], "other": []}
    title = None
    if kw_path:
        data = json.loads(Path(kw_path).read_text())
        title = data.get("job_title")
        for g in ("required", "preferred", "soft"):
            for item in data.get(g, []):
                if isinstance(item, str):
                    groups[g].append({"term": item, "aliases": []})
                else:
                    groups[g].append({"term": item["term"], "aliases": item.get("aliases", [])})
    seen = {normalize(k["term"]).strip() for g in groups.values() for k in g}
    seen |= {normalize(a).strip() for g in groups.values() for k in g for a in k["aliases"]}
    jd_n = normalize(jd_text)
    for term in LEXICON:
        tl = term.lower()
        if normalize(term).strip() in seen:
            continue
        if len(tl) <= 2 and term not in ("Go", "R", "C"):
            continue
        if term in ("C", "R", "Go"):
            # single-letter languages only count when written like a language list item
            if not re.search(r"(?<![A-Za-z+#])" + re.escape(term) + r"(?![A-Za-z+#])[,/ ]", jd_text):
                continue
        if term_regex(term).search(jd_n):
            groups["soft" if tl in SOFT and not kw_path else "other"].append({"term": term, "aliases": []})
            seen.add(normalize(term).strip())
    return title, groups


WEIGHTS = {"required": 3, "preferred": 2, "soft": 1, "other": 1}


def score(resume_text, pages, title, groups):
    rn = normalize(resume_text)
    detail, got, total = {}, 0, 0
    for g, items in groups.items():
        matched, missing = [], []
        for k in items:
            (matched if contains(rn, k["term"], k["aliases"]) else missing).append(k["term"])
        detail[g] = {"matched": matched, "missing": missing}
        got += WEIGHTS[g] * len(matched)
        total += WEIGHTS[g] * len(items)
    kw_score = 100.0 * got / total if total else 0.0

    checks = {
        "email": bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", resume_text)),
        "phone": bool(re.search(r"\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}", resume_text)),
        "linkedin": "linkedin" in resume_text.lower(),
        "education_heading": bool(re.search(r"(?i)\beducation\b", resume_text)),
        "experience_heading": bool(re.search(r"(?i)\bexperience\b", resume_text)),
        "skills_heading": bool(re.search(r"(?i)\bskills\b", resume_text)),
        "text_extractable": len(resume_text.strip()) > 500,
        "within_2_pages": (pages is None) or pages <= 2,
    }
    if title:
        core = re.sub(r"(?i)\b(intern(ship)?|co-?op|i{1,3}|senior|junior|sr\.?|jr\.?|level \d|new grad|20\d\d|summer|fall|spring)\b", " ", title)
        core = re.sub(r"[^A-Za-z0-9+#/ .]", " ", core).strip()
        checks["job_title_match"] = bool(core) and contains(rn, re.sub(r"\s+", " ", core))
    fmt_score = 100.0 * sum(checks.values()) / len(checks)
    overall = 0.8 * kw_score + 0.2 * fmt_score
    return {"ats_score": round(overall, 1), "keyword_score": round(kw_score, 1),
            "format_score": round(fmt_score, 1), "format_checks": checks, "keywords": detail}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jd", required=True)
    ap.add_argument("--keywords")
    ap.add_argument("--resume", action="append", required=True)
    ap.add_argument("--threshold", type=float, default=75.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    jd_text = Path(args.jd).read_text(errors="ignore")
    title, groups = load_keywords(args.keywords, jd_text)
    results = {}
    for r in args.resume:
        p = Path(r)
        res = score(read_text(p), page_count(p), title, groups)
        res["passes_threshold"] = res["ats_score"] > args.threshold
        results[p.name] = res

    if args.json:
        print(json.dumps({"job_title": title, "threshold": args.threshold, "results": results}, indent=2))
        return
    for name, res in results.items():
        flag = "PASS" if res["passes_threshold"] else "BELOW TARGET"
        print(f"\n=== {name}: ATS {res['ats_score']}%  [{flag} >{args.threshold:.0f}%]  "
              f"(keywords {res['keyword_score']}%, format {res['format_score']}%)")
        for g in ("required", "preferred", "soft", "other"):
            d = res["keywords"][g]
            if d["matched"] or d["missing"]:
                print(f"  {g:9s} matched {len(d['matched'])}/{len(d['matched']) + len(d['missing'])}"
                      + (f" | missing: {', '.join(d['missing'])}" if d["missing"] else ""))
        failed = [k for k, v in res["format_checks"].items() if not v]
        if failed:
            print("  format issues: " + ", ".join(failed))


if __name__ == "__main__":
    main()
