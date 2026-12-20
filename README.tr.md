# Kapıcı

[English](README.md) | **Türkçe**

Kapıcı, **kendi** ev ağınızdaki cihazları düzenli olarak tarar, bir envanter tutar ve daha önce görülmemiş bir cihaz bağlandığında sizi uyarır.

> **Durum:** Geliştirme aşamasında. `kapici scan` ağındaki cihazları listeliyor ve envantere kaydediyor; yeni cihazlar ntfy ile telefonuna bildirilebiliyor.

## Yalnızca kendi ağınızda kullanın

Kapıcı yalnızca sahibi olduğunuz veya taranması için açık izin aldığınız ağlarda kullanılmak üzere tasarlanmıştır. Başkasının ağını izinsiz taramak birçok ülkede yasa dışıdır. Araç bu sınırı kodda da uygular:

- Yalnızca özel IP aralıkları (RFC 1918: 10/8, 172.16/12, 192.168/16) taranır.
- Yalnızca ARP kullanılır; port taraması, trafik dinleme veya cihaza müdahale yoktur.
- Veriler yalnızca sizin bilgisayarınızda kalır. Telemetri yoktur.

Ayrıntılar: [docs/tr/etik-kullanim.md](docs/tr/etik-kullanim.md).

## Kullanım

```bash
# Yerel ağı otomatik bul ve tara
sudo kapici scan

# Ya da ağı kendin belirt
sudo kapici scan --network 192.168.1.0/24
```

ARP taraması ham soket erişimi ister, bu yüzden şimdilik `kapici scan` komutu `sudo` ile çalışır. Root olmadan, yalnızca `CAP_NET_RAW` yetkisiyle çalışan kurulum systemd servisiyle birlikte gelecek (Hafta 7). Sistemdeki Python'a `setcap` uygulamaktan kaçın: bu, makinedeki her Python betiğine ham soket erişimi verir.

Her tarama yerel bir envantere kaydedilir (`~/.local/share/kapici/kapici.db`, yalnızca senin okuyabileceğin izinlerle; `sudo` ile çalışınca root'un ev dizininde durur). Cihaz bulan ilk tarama başlangıç envanteri olur ve uyarı üretmez. Sonrasında `kapici scan` cihazları `NEW` (yeni), `BACK` (24 saatten uzun süre yoktu) veya `IP CHANGED` (IP değişti) olarak işaretler. Hiçbir şey kaydetmeden taramak için `--no-save`, Kapıcı'nın gördüğü tüm cihazları listelemek için `kapici devices` kullanılır. Tek tek görülme kayıtları 30 gün sonra silinir.

Kapıcı her cihaz için üreticiyi (Scapy ile gelen çevrimdışı OUI veritabanından) ve hostname'i de gösterir (ters DNS sorgusu, bilgisayarının zaten kullandığı DNS sunucusuna sorulur; `--no-resolve` ile kapatılır). Telefonlar ve dizüstü bilgisayarlar çoğu zaman rastgele "özel" MAC adresi kullanır: bunlar `(random MAC)` olarak işaretlenir ve adres değiştiğinde aynı cihaz yeniden `NEW` görünebilir.

Kapıcı genel ağları ve /24'ten büyük ağları reddeder (/16'ya kadar izin vermek için `--allow-large`).

### Bildirimler

Kapıcı, ağa yeni bir cihaz bağlandığında [ntfy](https://ntfy.sh) üzerinden telefonuna bildirim gönderebilir. Ayarlar yalnızca ortam değişkenlerinden okunur (makinedeki diğer kullanıcıların görebileceği komut satırı seçeneklerinden asla okunmaz). Kabuk geçmişine düşmemeleri ve ekranda görünmemeleri için `read -rs` ile gir:

```bash
read -rs KAPICI_NTFY_URL && export KAPICI_NTFY_URL       # örn. https://ntfy.sh/uzun-rastgele-bir-konu
read -rs KAPICI_NTFY_TOKEN && export KAPICI_NTFY_TOKEN   # yalnızca ntfy sunucun token istiyorsa
sudo --preserve-env=KAPICI_NTFY_URL,KAPICI_NTFY_TOKEN kapici notify-test
sudo --preserve-env=KAPICI_NTFY_URL,KAPICI_NTFY_TOKEN kapici scan
```

- Herkese açık ntfy.sh sunucusunda konu adını bilen herkes mesajları okuyabilir. Bu yüzden uzun ve rastgele bir ad seç, daha iyisi kendi ntfy sunucunu token ile kullan.
- Kendi ağındaki bir ntfy sunucusu dışında `https` zorunludur.
- Varsayılan olarak yalnızca `new` (yeni cihaz) bildirilir. Daha fazlası için `--notify-on new,back,ip_changed`, hiçbiri için `--notify-on ""` kullan. Güvenilir olarak işaretlenen cihazlar hiç bildirilmez.
- Her olay bir kez gönderilir. Gönderim başarısız olursa tarama yine başarılı sayılır ve olay 24 saate kadar sonraki taramalarda yeniden denenir.
- `sudo` ortam değişkenlerini sildiği için `--preserve-env` gerekir. İleride bunun yerini bir ayar dosyası alacak.

## Planlanan özellikler (v0.1)

- Yerel alt ağda ARP taraması
- Cihaz envanteri (MAC, IP, üretici, ilk/son görülme) SQLite'ta
- Yeni cihaz bağlanınca ntfy ile bildirim
- Tanıdık cihazlara takma ad verme
- CSV/JSON dışa aktarma ve yedekleme
- İngilizce ve Türkçe arayüz

## Geliştirme

### GitHub Codespaces'te

Depoyu GitHub'da açın ve **Code → Codespaces → Create codespace on main** seçin. Kapsayıcı Python 3.12'yi ve geliştirme araçlarını kendisi kurar. Hazır olunca terminalde `pytest`, `ruff check .` ve `mypy` çalıştırın.

Codespace sizin ev ağınızda değil bulutta çalışır, bu yüzden cihazlarınızı tarayamaz. Gerçek taramaları kendi bilgisayarınızda yapın. İşiniz bitince codespace'i durdurun ki ücretsiz kotanız boşa harcanmasın.

### Kendi bilgisayarınızda

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
mypy
```

Katkılar Türkçe veya İngilizce olabilir. Bkz. [CONTRIBUTING.md](CONTRIBUTING.md).

## Lisans

[MIT](LICENSE)
