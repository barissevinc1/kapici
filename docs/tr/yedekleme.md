# Yedekleme ve dışa aktarma

[English](../backups.md)

Windows'ta aşağıdaki komutlarda `kapici` yerine `~\kapici\Scripts\kapici` yazın (bkz. [kurulum.md](kurulum.md#windows)). Linux'ta taramayı `sudo` ile yapıyorsanız burada da `sudo` kullanın; zamanlanmış tarama kullanıyorsanız kendi hesabınızı kullanın. `sudo` ile yazılan dosyalar root'a ait olur.

## Yedek alın

```bash
kapici backup
```

Bu komut cihazlarınızı, adlarını, tarama geçmişini ve ev ağını envanterin yanındaki `backups` klasörüne kaydeder ve dosyanın tam yolunu yazar. Tarama sürerken de güvenle çalışır. Var olan bir dosyanın üzerine asla yazılmaz, eski yedekler de silinmez.

Aynı diskteki yedek, disk bozulduğunda işe yaramaz. Arada bir başka bir yere de yedek alın. Bunun için var olan bir klasörü ya da yeni bir dosya adını yazın:

```powershell
# Windows: E: bir USB bellek
kapici backup E:\
```

```bash
# Linux
kapici backup /media/usb
```

**Yedeğe girmeyenler:** ntfy topic'i ve token'ı sır olduğu için bildirim ayarlarınız, bir de zamanlanmış taramaların günlüğü ve durum dosyası.

**Yedekler şifrelenmez.** Dosyayı okuyabilen herkes cihazlarınızı ve MAC adreslerini görür. USB belleklerin çoğu zaman kendi koruması yoktur. Eşitlenen klasörler (OneDrive, Dropbox) ise dosyayı o hizmete gönderir.

## Yedeğe dönün

```bash
kapici restore DOSYA
```

Kapıcı dosyayı denetler, mevcut envanteriniz ile yedeği alt alta gösterir ve bir şey değiştirmeden önce sorar. Önce mevcut envanteri kaydeder, sonunda da geri yüklemeyi geri alan komutu yazar. Bozuk ya da yabancı bir dosya reddedilir. O sırada tarama sürüyorsa Kapıcı birkaç saniye bekler, sonra hiçbir şeyi değiştirmeden vazgeçer.

Mevcut envanteriniz bozuksa Kapıcı onu `backups` klasöründe dosya olarak saklar ve yerine yedeği koyar.

Sonrasında:

- Yedek alındıktan sonra ilk kez görülen cihazlar yeniden `YENİ` görünür ve bildirilir.
- Yedek alındığında bekleyen bildirimler gönderilmez.
- Ev ağı yedekteki ağ olur. Aradan geçen sürede modeminizi değiştirdiyseniz `kapici home forget` çalıştırıp evdeyken yeniden tarayın.

## Başka bir bilgisayara taşıyın

1. Eski bilgisayarda, hedef olarak USB belleği yazıp `kapici backup` çalıştırın.
2. Yeni bilgisayara Kapıcı'yı kurun ve `kapici restore DOSYA` çalıştırın.
3. Bildirimleri `kapici notify init` ile yeniden kurun. Bu komut yeni bir topic oluşturur, ntfy uygulamasında ona abone olun.
4. Zamanlanmış tarama istiyorsanız `kapici schedule install` çalıştırın.

## Cihaz listesini dışa aktarın

```powershell
# Windows
kapici export "$HOME\cihazlar.csv" --separator ";"
```

```bash
# Linux
kapici export ~/cihazlar.csv
```

Biçimi dosya uzantısı belirler: `.csv` veya `.json`. Kapıcı var olan bir dosyanın üzerine yazmadan önce sorar.

- **Excel her şeyi tek sütunda mı gösteriyor?** Türkçe Excel sütunları noktalı virgülle ayırır. Komuta `--separator ";"` ekleyin.
- **Bir değerin başında `'` mi var?** Cihazlar hostname'lerini kendileri seçer ve tablo programının formül olarak çalıştıracağı bir ad seçebilir. Kapıcı CSV dosyalarında böyle metinlerin başına `'` koyar. JSON dosyalarında metin olduğu gibi kalır.
- Dışa aktarılan dosya geri yüklenemez. Bunun için `kapici backup` kullanın.

Dışa aktarılan dosya kişisel veri içerir. Paylaşmadan önce MAC adreslerini ve adları çıkarın, işiniz bitince dosyayı silin.
