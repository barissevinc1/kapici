# Kapıcı'yı kurun

[English](../install.md)

Windows 10/11 ya da Linux ve Python 3.12 veya daha yenisi gerekir. Kapıcı'daki her değişiklik Python 3.12–3.15 ile denenir. Kapıcı'yı yalnızca sahibi olduğunuz veya taramak için izin aldığınız ağlarda kullanın; bkz. [etik-kullanim.md](etik-kullanim.md).

Kapıcı kendine ait bir klasöre (Python "sanal ortamı") kurulur, böylece başka programlarla karışmaz.

## Windows

1. Python'u ve Npcap'i [windows.md](windows.md) sayfasının 1. ve 2. adımlarındaki gibi kurun.
2. PowerShell'i açın ve klasör adının boşta olduğunu kontrol edin. Yanıt `False` olmalı:

```powershell
Test-Path "$HOME\kapici"
```

   Yanıt `True` ise bu adda bir klasörünüz zaten vardır, belki de kaynak kodun bir kopyası. Aşağıdaki bütün komutlarda `kapici-app` gibi başka bir klasör adı kullanın.

3. Kapıcı'yı kurun:

```powershell
py -m venv "$HOME\kapici"
~\kapici\Scripts\pip install kapici
~\kapici\Scripts\kapici version
```

Rehberlerde yalnızca `kapici` yazar. Windows'ta onun yerine `~\kapici\Scripts\kapici` yazın. Ya da her yeni PowerShell penceresinde bir kez şunu çalıştırın, sonrasında `kapici` yeterlidir:

```powershell
~\kapici\Scripts\Activate.ps1
```

PowerShell betik çalıştırmayı reddederse tam yolu kullanmaya devam edin. Kapıcı için bu ayarı gevşetmeniz gerekmez.

## Linux

Önce Python sürümüne bakın. 3.12 veya daha yüksek olmalı; sisteminiz daha eskiyse dağıtımınızın yeni bir sürümünü kullanın:

```bash
python3 --version
```

Sonra Kapıcı'yı kurun:

```bash
sudo python3 -m venv /opt/kapici
sudo /opt/kapici/bin/pip install kapici
sudo ln -s /opt/kapici/bin/kapici /usr/local/bin/kapici
sudo kapici version
```

- Debian ve Ubuntu önce `sudo apt install python3-venv` isteyebilir.
- `sudo kapici` bulunamazsa sisteminiz `sudo` ile `/usr/local/bin` klasörüne bakmıyordur. Onun yerine `sudo /opt/kapici/bin/kapici` yazın.
- `kapici` yalnızca `sudo` ile çalışıyorsa sisteminiz klasörleri başkalarının okuyamayacağı şekilde oluşturuyordur. `sudo chmod -R a+rX /opt/kapici` çalıştırın.
- Klasör bilerek root'a aittir. Taramalar `sudo` ile çalışır; program ev klasörünüzde olsaydı, sizin adınıza çalışan herhangi bir program root olarak çalışacak kodu değiştirebilirdi.

## İlk tarama

Evde, kendi ağınızda olun. Linux'ta:

```bash
sudo kapici scan
```

Windows'ta:

```powershell
~\kapici\Scripts\kapici scan
```

Kaydedilen ilk tarama ev ağınızı ve cihazlarınızı kaydeder. Gösterdiği modem adresinin sizin modeminiz olduğunu kontrol edin. Ardından [bildirimleri](bildirimler.md) ve [zamanlanmış taramaları](zamanlanmis-tarama.md) kurabilirsiniz.

## Güncelleyin

Önce envanteri yedekleyin. Windows'ta:

```powershell
~\kapici\Scripts\kapici backup
~\kapici\Scripts\pip install --upgrade kapici
```

Linux'ta (envanteriniz root'a aitse `sudo kapici backup` kullanın):

```bash
kapici backup
sudo /opt/kapici/bin/pip install --upgrade kapici
```

Envanter, ayarlar ve zamanlama yerinde kalır. Yenilikler [değişiklik listesinde](../../CHANGELOG.md) yazar (İngilizce).

Kapıcı'yı kurarken kullandığınız Python sürümünü kaldırır ya da değiştirirseniz Kapıcı çalışmaz olur. Program klasörünü aşağıdaki gibi silin, Kapıcı'yı yeniden kurun ve `kapici schedule install` komutunu yeniden çalıştırın (`--every` için [aşağıdaki](#kaynak-kodun-kopyasından-geçiş) nota bakın). Verileriniz o klasörde değildir.

## Kaldırın

Önce zamanlanmış taramaları kapatın. Windows'ta:

```powershell
~\kapici\Scripts\kapici schedule remove
```

Linux'ta:

```bash
sudo kapici schedule remove
```

**Yalnızca zamanlanmış taramaların kaldırıldığını ya da kurulu olmadığını söylerse devam edin.** Sonra programı silin. Windows'ta Kapıcı'yı kurduğunuz klasörü yazın. Komut, klasörü yalnızca bir sanal ortamsa siler; kaynak kodun bir kopyasına dokunmaz:

```powershell
if (Test-Path "$HOME\kapici\pyvenv.cfg") { Remove-Item -Recurse "$HOME\kapici" }
```

Linux'ta:

```bash
sudo rm /usr/local/bin/kapici
sudo rm -r /opt/kapici
```

Geri dönerseniz diye envanteriniz ve ayarlarınız yerinde kalır. **Onları da silmek için** şu klasörleri kendiniz kaldırın. Bu, cihaz listesini, adları ve yanındaki yedekleri siler ve geri alınamaz:

- Windows: `%LOCALAPPDATA%\kapici` ve `%APPDATA%\kapici`
- Linux: `~/.local/share/kapici` ve `~/.config/kapici`; `sudo` ile tarama yaptıysanız `/root` altındaki aynı klasörler de; ayrıca zamanlanmış taramaların önbelleği `/var/cache/kapici`

## Kaynak kodun kopyasından geçiş

Kapıcı'yı şimdiye kadar deponun bir kopyasından çalıştırdıysanız yukarıdaki gibi, **farklı** bir klasöre kurun. Envanterinizi ve ayarlarınızı kendisi bulur. Ardından yeni yerinden `kapici schedule install` çalıştırın (Linux'ta `sudo` ile): bunu yapana kadar zamanlama eski kopyayı başlatır. Başka bir aralık seçtiyseniz onu yeniden yazın, örneğin `--every 60`; yazmazsanız Kapıcı 15 dakikada bir tarar.

Eski klasörü silmeden önce `kapici schedule status` çalıştırın (`sudo` olmadan). `Uyarı: taramalar başka bir Kapıcı kurulumunu kullanıyor` dememeli.
