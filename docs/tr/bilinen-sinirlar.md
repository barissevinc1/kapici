# Bilinen sınırlar

[English](../known-limits.md)

Kapıcı'nın henüz iyi ele almadığı küçük durumlar ve bunlarda ne yapabileceğiniz:

- **`-` ile başlayan ad** seçenek sanılır. Cihazdan önce `--` yazın: `kapici name set -- 192.168.1.5 "-tv"`.
- **Bazı birleşik emojiler**, örneğin aile emojisi ya da bölge bayrakları, görünmeyen karakterler içerir ve adlarda kabul edilmez. Basit emojiler çalışır.
- **Yarıda kesilen bir yedekleme**, örneğin bilgisayar kapanırsa, boş bir dosya ve yanında `.kapici-….tmp` adlı gizli bir dosya bırakabilir. İkisini de silip `kapici backup` komutunu yeniden çalıştırın: gizli dosyada envanterinizin tam bir kopyası, yani kişisel veri bulunabilir. `kapici restore` boş dosyayı reddeder ve hiçbir şeyi değiştirmez.
- **Tarama sürerken zamanlamayı kaldırmak**, o tarama bitince `schedule.log` ve `schedule-state.json` dosyalarını geri getirebilir. Zararları yoktur, isterseniz silin.
- **`sudo -E kapici language`** (Linux) ayar dosyanızı root'a ait bırakabilir. O zaman kendi taramalarınız dosyayı okuyamaz. `-E` kullanmayın. Düzeltmek için `sudo chown -R "$USER" ~/.config/kapici` çalıştırın.
- **Bazı metinler İngilizce kalır:** "Usage" ve yanlış seçeneklerle ilgili mesajlar. İşletim sisteminden veya SQLite'tan gelen hatalar başka bir dilde olabilir.
