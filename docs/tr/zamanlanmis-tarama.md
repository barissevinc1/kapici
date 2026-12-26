# Zamanlanmış tarama

[English](../scheduled-scans.md)

Kapıcı, bilgisayarınız açıkken kendi kendine tarama yapabilir. Bunun için sisteminizin kendi zamanlayıcısını kullanır: Windows'ta Görev Zamanlayıcı, Linux'ta systemd. İki tarama arasında Kapıcı'ya ait hiçbir şey çalışmaz.

## Kurun

1. Önce evdeyken normal bir tarama yapın ki Kapıcı ev ağınızı tanısın. Zamanlanmış taramalar yalnızca o ağı tarar, yeni bir ev ağı kaydetmez.
2. Bildirim istiyorsanız `kapici notify init` çalıştırın (bkz. [bildirimler.md](bildirimler.md)).
3. Zamanlamayı kurun:

```powershell
# Windows, normal bir PowerShell'de (yönetici olarak değil)
.venv\Scripts\kapici schedule install
```

```bash
# Linux, kendi hesabınızdan
sudo .venv/bin/kapici schedule install
```

Kapıcı her 15 dakikada bir tarar. 5 ile 1440 dakika arasında başka bir aralık seçmek için `--every` kullanın: `kapici schedule install --every 60`. Aralığı değiştirmek için komutu istediğiniz zaman yeniden çalıştırabilirsiniz.

## Kontrol edin

`kapici schedule status` (`sudo` olmadan) tarama aralığını, son çalışmayı, son başarılı taramayı ve uyarı gönderilip gönderilemeyeceğini gösterir. Çıkış kodu her şey yolundaysa 0'dır. Zamanlama kurulu değilse, kapalıysa, başlayamıyorsa ya da üst üste üç kez başarısız olduysa 7'dir.

- **"Zamanlanmış taramalar kapalı"**: Görevi ya da zamanlayıcıyı biri veya bir program devre dışı bırakmıştır. `kapici schedule install` (Linux'ta `sudo` ile) yeniden açar.
- **"Beklenenden uzun süre önce"**: Son çalışmanın üzerinden üç aralıktan fazla zaman geçmiştir. Bilgisayar kapalı kaldıysa ya da uyuduysa bu normaldir. Sürekli açıktıysa `kapici schedule install` komutunu yeniden çalıştırın.

Envanterin yanında `schedule.log` adlı kısa bir günlük tutulur. İçinde saatler, sonuçlar ve cihaz sayıları vardır, adres yoktur.

## Taramalar üst üste başarısız olursa

Üst üste üç başarısız taramadan sonra Kapıcı tek bir bildirim gönderir: "Kapıcı taramayı durdurdu". Yeni bir uyarı ancak taramalar düzelip yeniden bozulursa gelir. Bunun için bildirimlerin kurulu olması gerekir; kurulu değilse durumu yalnızca `kapici schedule status` gösterir.

Sık görülen nedenler:

- **Kapıcı paket gönderemiyor (Windows).** Npcap kurulu değildir ya da yalnızca yöneticiler için kurulmuştur. Npcap'i bu kısıtlama olmadan yeniden kurun. Bunun yerine zamanlanmış görevi yönetici olarak çalıştırmayın.
- **Modem yanıt vermedi.** Ağ kesiktir ya da bir VPN bağlantıyı üzerine almıştır.

## Bilmeniz gerekenler

- Taramalar yalnızca bilgisayar açıkken çalışır. Windows'ta oturumunuzun da açık olması gerekir; ekranın kilitli olması sorun değildir.
- Evden uzakta olmak hata sayılmaz, bu yüzden uyarı da gelmez. **Modeminizi değiştirirseniz** Kapıcı yine evde olmadığını sanır: `kapici home forget` ve ardından normal bir tarama çalıştırın. Son başarılı taramanın ne kadar eski olduğunu `kapici schedule status` gösterir.
- Bağlantınızı üzerine alan bir VPN, taramaların "ev ağında değil" ya da "modem yanıt vermedi" sonucuyla durmasına yol açar.
- Kapıcı'nın kurulu olduğu klasörü taşır ya da silerseniz taramalar başlayamaz ve Kapıcı bunu size bildiremez. Yeni yerinden çalıştırdığınız `kapici schedule status` durumu söyler. Taşıdıktan sonra `kapici schedule install` komutunu yeniden çalıştırın.

## Linux ayrıntıları

Servis, `sudo` kullandığınız hesapla çalışır, asla root olarak çalışmaz. Tek ek yetkisi `CAP_NET_RAW`'dır ve yalnızca Kapıcı'nın kendi veri klasörüne ve bir önbelleğe yazabilir.

- `sudo kapici scan` envanterini root'un ev dizininde tutar, servis orayı okuyamaz. Kendi hesabınızda henüz envanter yoksa ya da boşsa `schedule install`, root'un envanterini ve bildirim ayarlarını size kopyalamayı önerir. Root'taki kopya yedek olarak kalır.
- Bundan sonra `sudo kapici scan` yine root'taki kopyayı kullanır. Elle tarama başlatmak için onun yerine `sudo systemctl start kapici-scan.service`, sonucu görmek için `kapici devices` kullanın.
- `kapici home forget` komutundan sonra ya da modeminizi değiştirdiyseniz yeni ev ağını kendi envanterinize kaydedin: `sudo kapici scan --db ~/.local/share/kapici/kapici.db`.
- Servis `KAPICI_NTFY_TOKEN` gibi ortam değişkenlerini ya da özel bir `XDG_DATA_HOME` değerini görmez. Token'ı ayar dosyasına yazın.
- Linux servisi henüz gerçek donanımda denenmedi. Deneyimlerinizi bildirmeniz bizi sevindirir.

## Kaldırın

`kapici schedule remove` (Linux'ta `sudo` ile) zamanlamayı, günlüğünü ve durum dosyasını siler. Envanter, ev ağı ve ayarlarınız kalır.

Kapıcı'nın kendisi artık yoksa zamanlamayı elle kaldırın:

- Windows: Görev Zamanlayıcı'yı açıp adı "Kapici scan" ile başlayan görevi silin.
- Linux:

```bash
sudo systemctl disable --now kapici-scan.timer
sudo rm /etc/systemd/system/kapici-scan.service /etc/systemd/system/kapici-scan.timer
sudo systemctl daemon-reload
```
