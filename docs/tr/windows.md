# Windows'ta Kapıcı

[English](../windows.md)

Kapıcı Windows 10 ve 11'de çalışır. ARP isteklerini, Nmap ve Wireshark'ın da kullandığı paket sürücüsü **Npcap** üzerinden gönderir. Npcap'in lisansı Kapıcı'nın onu birlikte dağıtmasına izin vermediği için Npcap'i kendiniz kurarsınız.

## 1. Python'u kurun

[python.org](https://www.python.org/downloads/windows/) adresinden Python 3.12 veya daha yenisini kurun. Kurulumun ilk ekranında **Add python.exe to PATH** kutusunu işaretleyin.

## 2. Npcap'i kurun

Kurulum dosyasını [npcap.com](https://npcap.com/#download) adresinden indirip çalıştırın.

- "Install Npcap in WinPcap API-compatible Mode" seçeneğini **kapatın**.
- "Restrict Npcap driver's access to Administrators only" sizin tercihiniz:
  - **Açık:** Paket gönderebilmek için terminali **Yönetici olarak çalıştır** ile açmanız gerekir. Daha güvenlidir, çünkü sizin adınıza çalışan diğer programlar da sürücüyü kullanamaz.
  - **Kapalı:** Kapıcı normal bir terminalden çalışır.

## 3. Kapıcı'yı kurun

Depoyu indirdiğiniz klasörde PowerShell'i açın:

```powershell
py -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\kapici scan
```

Kapıcı Npcap gerektiğini söylerse 2. adımı kontrol edin. Yalnızca yöneticiler seçeneğini açtıysanız PowerShell'i **Yönetici olarak çalıştır** ile açıp komutu yeniden çalıştırın.

## Verileriniz nerede durur

Envanter `%LOCALAPPDATA%\kapici\kapici.db` dosyasında saklanır. Bu klasör kullanıcı profilinizin içindedir: varsayılan olarak yalnızca siz, SYSTEM ve yöneticiler okuyabilir. Kapıcı Linux'ta dosya izinlerini ayrıca "yalnızca sahibi" olarak ayarlar; Windows'ta bunun yerine profilin bu izinlerine güvenir.

## Ev ağı kilidini deneyin

1. Evdeyken `.venv\Scripts\kapici scan` çalıştırın. `Home network saved: …, router …` satırı çıkmalı. Yazan modem adresinin sizin modeminiz olduğunu kontrol edin.
2. Yeniden çalıştırın: uyarı olmadan taramalı.
3. `.venv\Scripts\kapici home` kayıtlı ev ağını gösterir.
4. Bilgisayarı telefonunuzun hotspot'una bağlayıp yeniden tarayın. Kapıcı `Not on your home network` mesajıyla durmalı ve hiçbir cihaz listelememeli.

Çıktıyı bir yere yapıştıracaksanız önce MAC adreslerini gizleyin: bunlar kişisel veri sayılır.

## Zamanlanmış tarama

Zamanlanmış tarama (Windows Görev Zamanlayıcı) sonraki bir sürümde gelecek. Şimdilik `kapici scan` komutunu kendiniz çalıştırın.
