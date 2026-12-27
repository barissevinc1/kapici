# Windows'ta Kapıcı

[English](../windows.md)

Kapıcı Windows 10 ve 11'de çalışır. ARP isteklerini, Nmap ve Wireshark'ın da kullandığı paket sürücüsü **Npcap** üzerinden gönderir. Npcap'in lisansı Kapıcı'nın onu birlikte dağıtmasına izin vermediği için Npcap'i kendiniz kurarsınız.

## 1. Python'u kurun

[python.org](https://www.python.org/downloads/windows/) adresinden Python 3.12 veya daha yenisini kurun. Sonra PowerShell'i açıp `py --version` çalıştırın: 3.12 veya daha büyük bir sürüm göstermeli.

## 2. Npcap'i kurun

Kurulum dosyasını [npcap.com](https://npcap.com/#download) adresinden indirip çalıştırın.

- "Install Npcap in WinPcap API-compatible Mode" seçeneğini **kapatın**.
- "Restrict Npcap driver's access to Administrators only" sizin tercihiniz:
  - **Açık:** Paket gönderebilmek için terminali **Yönetici olarak çalıştır** ile açmanız gerekir. Daha güvenlidir, çünkü sizin adınıza çalışan diğer programlar da sürücüyü kullanamaz.
  - **Kapalı:** Kapıcı normal bir terminalden çalışır. Zamanlanmış taramalar için bu gerekir.

## 3. Kapıcı'yı kurun

[kurulum.md](kurulum.md#windows) sayfasını izleyin, sonra ilk taramanızı yapın:

```powershell
~\kapici\Scripts\kapici scan
```

Kapıcı Npcap gerektiğini söylerse 2. adımı kontrol edin. Yalnızca yöneticiler seçeneğini açtıysanız PowerShell'i **Yönetici olarak çalıştır** ile açıp komutu yeniden çalıştırın.

## Güvenlik yazılımınız tepki verirse

Antivirüs ve uç nokta koruma yazılımları (örneğin Kaspersky) Kapıcı'yı ilk çalıştığında işaretleyebilir. Bunun iki nedeni var ve hiçbiri Kapıcı'nın zararlı olduğu anlamına gelmez:

- **Tanınmayan bir program.** `~\kapici\Scripts` içindeki `kapici.exe`, pip'in kurulum sırasında oluşturduğu küçük bir başlatıcıdır. İmzasızdır ve bilgisayarınıza özgüdür, bu yüzden itibar servisleri onu hiç görmemiştir. Örneğin Kaspersky onu "güvenilirlik grubu tanımlanamıyor" gerekçesiyle "Düşük Kısıtlamalı" gruba koyar. `python.exe` ise Python Software Foundation tarafından imzalıdır ve normalde güvenilir sayılır.
- **Ağ taraması.** Kapıcı ağınızdaki her adrese, birkaç milisaniye arayla ARP isteği gönderir. Bazı ürünler bu deseni ağ taraması olarak tanır.

Önerilerimiz:

- Kapıcı çalışmaya devam ediyorsa kısıtlamayı olduğu gibi bırakın. Kapıcı'nın elinden alınan yetkilere ihtiyacı yoktur ve kısıtlama sizi diğer tanınmayan programlara karşı korumayı sürdürür. `kapici.exe` dosyasını güvenilir gruba taşımayın.
- Kapıcı'yı başlatıcı yerine imzalı Python üzerinden de çalıştırabilirsiniz. Tamamen aynı işi yapar: `~\kapici\Scripts\python.exe -m kapici scan`.
- İstisna eklemeniz gerekiyorsa dar tutun: yalnızca bu klasördeki `~\kapici\Scripts\python.exe` dosyası ve yalnızca gördüğünüz tespit için. Python'un tamamını ya da bütün bir klasörü asla hariç tutmayın, çünkü bu her Python betiğini güvenlik yazılımınızdan gizler.
- Bir şeye izin vermeden önce tespit adını okuyun. Bilgilendirme türünde bir "kısıtlı grup" ya da "ağ taraması" olayı yukarıda anlatılan durumdur. Başka bir şey (beklemediğiniz bir dosyada adı konmuş bir tehdit) izin vermeden önce daha yakından bakmayı gerektirir.

## Verileriniz nerede durur

Envanter `%LOCALAPPDATA%\kapici\kapici.db` dosyasında saklanır. Bu klasör kullanıcı profilinizin içindedir: varsayılan olarak yalnızca siz, SYSTEM ve yöneticiler okuyabilir. Kapıcı Linux'ta dosya izinlerini ayrıca "yalnızca sahibi" olarak ayarlar; Windows'ta bunun yerine profilin bu izinlerine güvenir.

## Ev ağı kilidini deneyin

1. Evdeyken `~\kapici\Scripts\kapici scan` çalıştırın. `Ev ağı kaydedildi: …, modem …` satırı çıkmalı. Yazan modem adresinin sizin modeminiz olduğunu kontrol edin.
2. Yeniden çalıştırın: uyarı olmadan taramalı.
3. `~\kapici\Scripts\kapici home` kayıtlı ev ağını gösterir.
4. Bilgisayarı telefonunuzun hotspot'una bağlayıp yeniden tarayın. Kapıcı `Ev ağınızda değilsiniz` mesajıyla durmalı ve hiçbir cihaz listelememeli.

Çıktıyı bir yere yapıştıracaksanız önce MAC adreslerini gizleyin: bunlar kişisel veri sayılır.

## Zamanlanmış tarama

Evdeki ilk taramanızdan sonra normal bir PowerShell'de şunu çalıştırın:

```powershell
~\kapici\Scripts\kapici schedule install
```

Kapıcı bundan sonra, oturumunuz açıkken her 15 dakikada bir, pencere açmadan tarar. Bunun için Npcap'in "yalnızca yöneticiler" kısıtlaması **olmadan** kurulmuş olması gerekir (2. adım). Bkz. [zamanlanmis-tarama.md](zamanlanmis-tarama.md).
