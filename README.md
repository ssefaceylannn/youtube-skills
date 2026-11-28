# youtube-skills

YouTube kanalı için 11 Claude Code skill'i, Türkçe desteğiyle.

[Jakeschincariol/youtube-agent-skill](https://github.com/Jakeschincariol/youtube-agent-skill)
paketinin (MIT lisanslı) Türkçe uyarlamasıdır. Orijinal lisans `LICENSE` dosyasındadır.

## Skill'ler

| Komut | Ne yapar |
|---|---|
| `/yt-script` | Fikirden senaryo: 21 formülden kanca, puanlanmış, sonra sahne sahne metin |
| `/yt-package` | Başlık + kapak yazısını birlikte denetler (uzunluk, tekrar, belirsizlik) |
| `/yt-edit` | Transkriptten kesim listesi: ölü boşluk, dolgu sözcükler, tekrar çekimler |
| `/yt-chapters` | YouTube kurallarına uyan bölüm zaman damgaları |
| `/yt-retention` | Studio izlenme süresi verisinden izleyicinin ayrıldığı anlar |
| `/yt-shorts` | Uzun videodan Shorts adayları |
| `/yt-seo` | Açıklama, etiketler, arama metni |
| `/yt-comment` | Yorumlara kendi üslubunuzla yanıt taslakları |
| `/yt-plan` | Haftalık / aylık yükleme planı |
| `/yt-audit` | Kanal denetimi |
| `/yt-viral` | Nişinizde kendi kanalının medyanını en çok aşan videolar |

## Türkçe desteği

Orijinal betikler yalnızca İngilizce kelimelere bakıyordu. Bu sürümde:

- `yt-script/trlang.py`: ortak Türkçe modülü. Doğru küçük harf dönüşümü (I→ı, İ→i), Türkçe
  algılama, Türkçe dolgu / belirsiz / durak kelime listeleri.
- `hookscore.py`: Türkçe kancaları Türkçe kurallarla puanlar; ikinci tekil/çoğul ekleri
  (-sın, -sınız, -ınız, -ın), soru ekleri (mı/mi), Türkçe bedel ve merak kelimeleri, 7-18 kelime
  aralığı. Çıktı Türkçedir.
- `hooks.json`: 21 formülün her birine `name_tr`, `example_tr`, `match_tr` eklendi.
- `deadair.py`: Türkçe dolgu sesleri ve kelimeleri (ııı, eee, yani, işte, hani...).
- `title.py`: Türkçe belirsiz kelimeler, ek farkına rağmen kapak/başlık tekrarını yakalar.
- `chapters.py`: Türkçe durak kelimeleri, eklerden bağımsız konu değişimi tespiti.
- `swipe.py`: Türkçe başlıkları Türkçe formül kalıplarıyla sınıflandırır.

Dil her satır için otomatik algılanır; `--lang tr` ya da `--lang en` ile zorlanabilir.

Puanlar sezgiseldir: düşük puan "bir daha bak" demektir, yüksek puan garanti değildir.

## Kurulum

Bu repo içinde Claude Code açıldığında skill'ler `.claude/skills/` altından otomatik yüklenir.
Her klasörden kullanmak için:

```bash
./install.sh
```
