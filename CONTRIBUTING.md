# Contributing / Katkı

**English:** Issues and pull requests are welcome in English or Turkish. Code, comments, commit messages and identifiers are written in English so that anyone can follow them. User documentation is kept in both languages: when you change `README.md` or a file under `docs/`, please update its Turkish counterpart (`README.tr.md`, `docs/tr/`) too, or say in the PR that a translation is needed. Every text the program shows goes through `t("...")`, and its Turkish goes into `src/kapici/turkish.py`; the tests tell you if one is missing.

Never include real MAC addresses, IP addresses or device names from your network in issues, tests or screenshots.

**Türkçe:** Issue ve PR'lar Türkçe veya İngilizce açılabilir. Kod, yorumlar, commit mesajları ve tanımlayıcılar herkesin takip edebilmesi için İngilizce yazılır. Kullanıcı belgeleri iki dilde tutulur: `README.md` veya `docs/` altındaki bir dosyayı değiştirdiğinde Türkçe karşılığını (`README.tr.md`, `docs/tr/`) da güncelle ya da PR'da çeviri gerektiğini belirt. Programın gösterdiği her metin `t("...")` içinden geçer, Türkçesi `src/kapici/turkish.py` dosyasına yazılır; eksik olanı testler söyler.

Issue, test veya ekran görüntülerinde ağındaki gerçek MAC/IP adreslerini ve cihaz adlarını asla paylaşma.

## Setup / Kurulum

```bash
pip install -e ".[dev]"
pytest && ruff check . && ruff format --check . && mypy
```
