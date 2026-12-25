"""Every text of Kapici in Turkish, by its English original.

Rules: address the reader as "siz"; keep `{names}` and commands in backticks as they are; put
values where they need no suffix, because the right one depends on the value.
"""

TURKISH: dict[str, str] = {
    # config.py
    "{path} is not valid TOML: {error}": "{path} geçerli bir TOML dosyası değil: {error}",
    "The language line in {path} could not be changed safely; edit it there.": (
        "Dil satırı güvenle değiştirilemedi, dosyada kendiniz düzenleyin: {path}"
    ),
    # cli.py: language
    "Error: {problem}": "Hata: {problem}",
    "Show or choose the language of Kapici.": "Kapıcı'nın dilini gösterir veya değiştirir.",
    "Turkish, English, or the language of the system.": "Türkçe, İngilizce veya sistemin dili.",
    "Language: English (from KAPICI_LANG).": "Dil: Türkçe (KAPICI_LANG değişkeninden).",
    "Language: English (chosen with `kapici language`).": (
        "Dil: Türkçe (`kapici language` ile seçildi)."
    ),
    "Language: English (from the system).": "Dil: Türkçe (sistemden).",
    "Error: cannot write {path}: {error}": "Hata: dosya yazılamadı: {path}: {error}",
    "The environment variable KAPICI_LANG is set and wins until you remove it.": (
        "KAPICI_LANG ortam değişkeni ayarlı ve siz kaldırana kadar o geçerli."
    ),
}
