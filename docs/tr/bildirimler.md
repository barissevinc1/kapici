# Bildirimler

[English](../notifications.md)

Kapıcı, bir tarama daha önce hiç görmediği bir cihaz bulduğunda telefonunuza bildirim gönderebilir. Bunun için basit bir bildirim servisi olan [ntfy](https://ntfy.sh) kullanılır: Kapıcı bir ntfy sunucusundaki bir *topic*'e (kanal) mesaj bırakır, telefonunuzdaki ntfy uygulaması da o kanala abone olduğu için mesajı gösterir.

Bildirimler siz kurana kadar kapalıdır. Aşağıda anlatılan `[notify]` bölümü yoksa Kapıcı eskisi gibi çalışır.

## Hızlı başlangıç (ntfy.sh, ücretsiz, hesap gerekmez)

> **Linux:** Taramayı `sudo` ile yapıyorsanız aşağıdaki iki `notify` komutunu da `sudo` ile çalıştırın. Ayarlar Kapıcı'yı çalıştıran kullanıcıya aittir; root olarak yapılan tarama sizin ayarlarınızı değil root'unkileri (`/root/.config/kapici/config.toml`) okur. `sudo` normalde `KAPICI_NTFY_TOKEN` değişkenini de aktarmaz, bu yüzden token'ı o dosyaya yazın.

1. `kapici notify init` çalıştırın. Ayarları yeni ve rastgele bir topic ile yazar, sunucuyu ve topic'i ekrana basar.
2. Telefonunuza ntfy uygulamasını kurun (Android ya da iOS), **+** ile abonelik ekleyin ve topic'i girin. Sunucu varsayılan olan `https://ntfy.sh`.
3. `kapici notify test` çalıştırın. Telefonunuza bir deneme bildirimi gelmeli.

Bundan sonra yeni cihaz bulan her kayıtlı `kapici scan` tek bir bildirim gönderir ve en fazla 10 cihaz listeler. İlk tarama (başlangıç envanteriniz) bildirim göndermez. Kapıcı, siz bildirimleri kurmadan önce yeni cihazlar bulduysa ilk bildirim onları da içerir.

## Topic'i gizli tutun

Herkese açık ntfy.sh sunucusunda topic'in parolası yoktur: **topic adını bilen herkes bildirimlerinizi okuyabilir.** `kapici notify init` bu yüzden uzun ve rastgele bir ad üretir. Bu adı paylaşmayın, görünen ekran görüntüleri yayınlamayın. Kapıcı onu yalnızca `notify init` ve `notify test` çıktısında gösterir.

Varsayılan olarak mesajda yalnızca IP adresi ve üretici yer alır, örneğin `192.168.1.23 Apple`. `detail = "full"` seçmediğiniz sürece MAC adresleri ve cihaz adları (`kapici name set` ile verdikleriniz dahil) bilgisayarınızdan çıkmaz.

## Ayarlar

Ayarlar Linux'ta `~/.config/kapici/config.toml`, Windows'ta `%APPDATA%\kapici\config.toml` dosyasında durur:

```toml
[notify]
server = "https://ntfy.sh"     # ya da kendi sunucunuz
topic  = "kapici-..."          # `kapici notify init` üretir
# token = "tk_..."              # isteğe bağlı; ya da KAPICI_NTFY_TOKEN
detail = "minimal"              # "minimal" (IP + üretici) ya da "full" (+ verdiğiniz ad, cihaz adı, MAC)
events = ["new"]                # "new", "back", "ip_changed" seçeneklerinden istedikleriniz
```

- `events`: hangi durumlarda haber almak istediğiniz. `"back"`, bilinen bir cihazın 24 saatten uzun süre yokken geri döndüğü anlamına gelir. Tarama yapan bilgisayar sık sık kapalı kalıyorsa bunu açmayın: hafta sonu dönüşünde her cihaz "geri döndü" sayılır. `"ip_changed"` çoğu zaman gürültülüdür, çünkü modemler cihazlara yeni adresler dağıtır.
- Gönderim başarısız olursa (internet yok, sunucu çalışmıyor) tarama yine başarılı olur ve bir uyarı yazar. Bildirim sonraki taramayla gönderilir.
- Bildirimleri kapatmak için `[notify]` bölümünü silin, tek bir tarama için `kapici scan --no-notify` kullanın.

## Daha fazla gizlilik: token, ücretli plan ya da kendi sunucunuz

Sunucu `https://` kullanmalıdır. Kapıcı, `allow_http = true` ayarlanmadıkça düz `http://` adresi kabul etmez ve token'ı asla düz `http://` üzerinden göndermez. Yönlendirmeleri de izlemez, böylece token başka bir adrese yeniden gönderilemez.

Token isteyen bir sunucu kullanıyorsanız (ayrılmış topic'li ücretli ntfy.sh planı ya da kendi sunucunuz), token'ı Kapıcı'ya iki yoldan biriyle verin:

- **`KAPICI_NTFY_TOKEN` ortam değişkeni.** Windows'ta önerilen yol budur, çünkü Kapıcı orada ayar dosyasını kimlerin okuyabildiğini denetleyemez. `$env:KAPICI_NTFY_TOKEN = "..."` yalnızca o PowerShell penceresinde geçerlidir, zamanlanmış taramalar onu görmez. Onlar için Başlat menüsünden "Hesabınız için ortam değişkenlerini düzenleyin" penceresini açıp değişkeni oraya ekleyin, sonra oturumu kapatıp yeniden açın.
- **Dosyada `token = "tk_..."`.** Linux'ta Kapıcı, başka kullanıcıların okuyabildiği bir dosyadaki token'ı kullanmayı reddeder; dosyaya `chmod 600` uygulayarak düzeltin.

Kendi ntfy sunucunuzu çalıştırmak mesajların üçüncü tarafların makinelerinden geçmemesini sağlar. Bunun için sürekli açık bir bilgisayar ya da küçük bir bulut sunucusu gerekir. Sunucudaki ntfy sürümü 2.4.0 (Nisan 2023) veya daha yeni olmalıdır, çünkü eski sürümler Türkçe bildirim başlıklarını gösteremez. [ntfy belgelerinden](https://docs.ntfy.sh/config/) başlıca ayarlar:

- `auth-default-access: "deny-all"`: hesabı olmayan hiç kimse okuyamaz ve yazamaz.
- Kapıcı için topic'inize yalnızca **yazabilen** bir kullanıcı ve ona ait bir erişim token'ı (`ntfy token add`).
- Telefon uygulaması için kendinize topic'i okuyabilen bir kullanıcı.
- Sunucuya internete port açmak yerine Tailscale ya da WireGuard gibi bir VPN üzerinden erişin.
- iPhone: anlık bildirim için `upstream-base-url: "https://ntfy.sh"` ayarlayın. ntfy.sh bu durumda mesajın kendisini değil, yalnızca mesaj kimliğini ve topic'in özetini (hash) alır; telefon mesajı sizin sunucunuzdan çeker.
