# Pipeline CI

Joby z `.github/workflows/ci.yml` (GitHub Actions). Lint, testy i panel działają przy każdym pull requeście i pushu na `main`, a obrazy budują się tylko na `main`, żeby nie zużywać minut na każdej gałęzi. Wdrożenie jest ręczne, playbookiem z [deploy/README.md](../../deploy/README.md).

```mermaid
flowchart LR
    push(["push na main / pull request"])
    lint["lint<br>ruff check ."]
    test["test<br>pytest"]
    fe["frontend<br>typecheck, vitest, build"]
    build["images (tylko main)<br>docker build: backend, checker,<br>frontend, screenshots, simulator"]
    deploy{{"ansible-playbook site.yml<br>ręcznie"}}

    push --> lint
    push --> test
    push --> fe
    lint --> build
    test --> build
    fe --> build
    build -.-> deploy
```
