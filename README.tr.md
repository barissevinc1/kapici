# Kapıcı

[English](README.md) | **Türkçe**

Kapıcı, **kendi** ev ağınızdaki cihazları düzenli olarak tarar, bir envanter tutar ve daha önce görülmemiş bir cihaz bağlandığında sizi uyarır.

> **Durum:** Geliştirme aşamasında. `kapici scan` ağındaki cihazları listeliyor ve envantere kaydediyor, yeni bir cihaz bağlandığında telefonunuza bildirim de gönderebiliyor ([docs/tr/bildirimler.md](docs/tr/bildirimler.md)). Bilgisayarınız açıkken kendi kendine de tarayabiliyor ([docs/tr/zamanlanmis-tarama.md](docs/tr/zamanlanmis-tarama.md)).

## Yalnızca kendi ağınızda kullanın

Kapıcı yalnızca sahibi olduğunuz veya taranması için açık izin aldığınız ağlarda kullanılmak üzere tasarlanmıştır. Başkasının ağını izinsiz taramak birçok ülkede yasa dışıdır. Araç bu sınırı kodda da uygular:

- Yalnızca özel IP aralıkları (RFC 1918: 10/8, 172.16/12, 192.168/16) taranır.
- Yalnızca ARP kullanılır; port taraması, trafik dinleme veya cihaza müdahale yoktur.
- Bildirimleri açmadığınız sürece veriler yalnızca sizin bilgisayarınızda kalır. Bildirimler, yeni cihazların IP adresini ve üreticisini seçtiğiniz ntfy sunucusuna gönderir. Telemetri yoktur.

Ayrıntılar: [docs/tr/etik-kullanim.md](docs/tr/etik-kullanim.md).

## Kullanım

Kapıcı Linux'ta ve Windows 10/11'de çalışır. Windows'ta önce [docs/tr/windows.md](docs/tr/windows.md) rehberini izleyin (Npcap gerekir). Aşağıdaki `sudo` komutları Linux içindir.

```bash
# Yerel ağı otomatik bul ve tara
sudo kapici scan

# Ya da ağı kendin belirt
sudo kapici scan --network 192.168.1.0/24
```

ARP taraması ham soket erişimi ister, bu yüzden `kapici scan` komutu `sudo` ile çalışır. Zamanlanmış taramalar root olarak çalışmaz: systemd servisinin yalnızca `CAP_NET_RAW` yetkisi vardır. Sistemdeki Python'a `setcap` uygulamaktan kaçın: bu, makinedeki her Python betiğine ham soket erişimi verir.

Her tarama yerel bir envantere kaydedilir (`~/.local/share/kapici/kapici.db`, yalnızca senin okuyabileceğin izinlerle; `sudo` ile çalışınca root'un ev dizininde durur). Cihaz bulan ilk tarama başlangıç envanteri olur ve uyarı üretmez. Sonrasında `kapici scan` cihazları `YENİ`, `DÖNDÜ` (24 saatten uzun süre yoktu) veya `IP DEĞİŞTİ` olarak işaretler. Hiçbir şey kaydetmeden taramak için `--no-save`, Kapıcı'nın gördüğü tüm cihazları listelemek için `kapici devices` kullanılır. Tek tek görülme kayıtları 30 gün sonra silinir.

Kapıcı her cihaz için üreticiyi (Scapy ile gelen çevrimdışı OUI veritabanından) ve hostname'i de gösterir (ters DNS sorgusu, bilgisayarının zaten kullandığı DNS sunucusuna sorulur; `--no-resolve` ile kapatılır). Telefonlar ve dizüstü bilgisayarlar çoğu zaman rastgele "özel" MAC adresi kullanır: bunlar `(rastgele MAC)` olarak işaretlenir ve adres değiştiğinde aynı cihaz yeniden `YENİ` görünebilir.

Listelerde tanıyabilmek için cihazlarınıza ad verin:

```bash
kapici name set 192.168.1.23 "Salon televizyonu"
kapici name remove "Salon televizyonu"
```

Cihazı IP adresi, MAC adresi veya mevcut adıyla seçebilirsiniz. Birden fazla cihaz eşleşirse Kapıcı hiçbir şeyi değiştirmez ve eşleşenleri listeler. Rastgele adresi değiştiği için bir telefon yeniden `YENİ` görünürse yeni kayda aynı adı verin. Ad vermek hiçbir uyarıyı susturmaz. Linux'ta taramayı `sudo` ile yapıyorsanız burada da `sudo` kullanın; zamanlanmış tarama kullanıyorsanız kendi hesabınızı kullanın.

Kapıcı genel ağları ve /24'ten büyük ağları reddeder (/16'ya kadar izin vermek için `--allow-large`).

Kapıcı ayrıca ev ağınıza kilitlidir. Kaydedilen ilk tarama ağı ve modeminizin IP ile MAC adresini kaydeder. Bundan sonra Kapıcı başka bir ağdayken (kafe, iş yeri) hiçbir şey taramaz: bir mesajla ve 5 çıkış koduyla durur. Bu özellikle dizüstü bilgisayarda önemlidir, çünkü zamanlanmış tarama aksi halde bulunduğunuz ağı tarardı. Kayıtlı ev ağını `kapici home` gösterir. Modeminizi değiştirirseniz `kapici home forget` çalıştırıp yeniden tarayın; cihaz envanteriniz korunur.

Yeni bir cihaz bağlandığında telefonunuza bildirim almak için `kapici notify init` çalıştırın ve [docs/tr/bildirimler.md](docs/tr/bildirimler.md) rehberini izleyin.

Her 15 dakikada bir kendiliğinden taramak için ilk taramanızdan sonra `kapici schedule install` çalıştırın (Linux'ta `sudo` ile). Bkz. [docs/tr/zamanlanmis-tarama.md](docs/tr/zamanlanmis-tarama.md).

Envanteri `kapici backup` ile yedekleyin, `kapici restore DOSYA` ile yedeğe dönün, cihaz listesini `kapici export cihazlar.csv` ile tablo dosyasına yazın. Bkz. [docs/tr/yedekleme.md](docs/tr/yedekleme.md).

Henüz iyi çalışmayan küçük durumlar [docs/tr/bilinen-sinirlar.md](docs/tr/bilinen-sinirlar.md) sayfasında.

### Dil

Kapıcı, sisteminizin diline göre Türkçe veya İngilizce konuşur. Dili kendiniz seçmek için `kapici language tr` veya `kapici language en` çalıştırın; `kapici language auto` yeniden sistemin diline döner. Seçiminiz bildirimlerde ve zamanlanmış taramalarda da geçerlidir. Linux'ta `sudo` ile çalışan komutların ayarı ayrıdır: `sudo kapici language tr`.

Tek bir çalıştırma için `KAPICI_LANG` ortam değişkenini `tr` veya `en` yapın. Bazı mesajlar Typer kitaplığından, Windows'tan veya SQLite'tan gelir ve çevrilmez. Zamanlanmış taramaların günlüğü her zaman İngilizcedir.

## Planlanan özellikler (v0.1)

- Yerel alt ağda ARP taraması
- Cihaz envanteri (MAC, IP, üretici, ilk/son görülme) SQLite'ta
- Yeni cihaz bağlanınca ntfy ile bildirim (hazır)
- Windows ve Linux'ta zamanlanmış tarama (hazır)
- Tanıdık cihazlara takma ad verme (hazır)
- CSV/JSON dışa aktarma ve yedekleme (hazır)
- İngilizce ve Türkçe arayüz (hazır)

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
