# Video hattı: bir çalışmanın adımları

Bu dosya, bir oturumun (elle ya da zamanlanmış görevle başlatılmış) bir videoyu baştan sona nasıl
ürettiğini anlatır. Ayarlar `pipeline/config.json` dosyasında. Panel:
https://claude.ai/artifact/2rKnCLnXcTkyBvNjEkZ9ib

## Kesin kurallar

- **Hiçbir bilgi ya da rakam uydurulmaz.** Senaryodaki her iddia güvenilir bir kaynakla doğrulanır;
  kaynaklar açıklamaya yazılır. Doğrulanamayan cümle çıkarılır.
- **Kullanıcının kişisel Yahoo e-posta adresi ve ona bağlı hiçbir hesap (Claude hariç) bu projede
  kullanılmaz.** Gmail, Google Drive vb. bağlantılar bu iş için çağrılmaz. Kullanıcı aksini
  söyleyene kadar geçerli. (Adres bilerek buraya yazılmadı: repo herkese açık.)
- **Anahtarlar repoya yazılmaz.** Repo herkese açık.
- **Yükleme "Gizli" (private) yapılır**, kullanıcı bakıp herkese açar. Yapay zekâ sesi kullanıldığı
  yüklemede belirtilir.
- **ElevenLabs kotası korunur.** Shorts, uzun videonun sesinden kesilir; ek seslendirme yapılmaz.
  Seslendirmeden önce `GET /v1/user/subscription` ile kalan karakter kontrol edilir; senaryo
  kalan kotayı aşıyorsa çalışma durur ve panelde "Bekliyor: kota" yazar.

## Panel güncelleme

Her adım başlarken ve biterken panelin `runs/<çalışma-id>` belgesi güncellenir
(ArtifactData, `if_version` ile). Belge biçimi:

```json
{"title": "...", "status": "running|done|failed|waiting", "started": "ISO", "finished": "ISO|null",
 "current": "şu anki adımın adı", "chars_spent": 0, "note": "",
 "steps": [{"key": "topic|script|voice|visuals|edit|shorts1|package|seo|upload",
            "label": "...", "skill": "yt-...", "status": "...", "started": "ISO",
            "finished": "ISO|null", "note": "kısa sonuç"}]}
```

Çalışma bitince `system/state` belgesindeki `quota` (ElevenLabs'tan güncel) ve `next_run` yenilenir.
`video.py` kendi adımlarını `cikti/durum.json` dosyasına yazar; bu adımlar panele aynen aktarılır.

## Adımlar

| # | Anahtar | Ne yapılır | Skill |
|---|---|---|---|
| 1 | `topic` | Alt konu sırası `config.json`'daki `subtopics` üzerinden döner; daha önce işlenmemiş, merak uyandıran bir soru seçilir. Geçmiş konular `pipeline/gecmis.json`'da tutulur. | yt-viral, yt-plan |
| 2 | `script` | 5 kanca yazılır ve `hookscore.py` ile puanlanır; en iyisiyle senaryo sahnelere bölünür. Her sahne: `text` (Türkçe), `query` (Pixabay için İngilizce 2-3 kelime). Shorts için 2-3 sahne grubu seçilir. Bilgiler doğrulanır, kaynaklar not edilir. | yt-script |
| 3 | `voice`, `visuals`, `edit`, `shorts*` | `python3 pipeline/video.py plan.json --out cikti/<id>` | yt-edit, yt-shorts |
| 4 | `package` | Başlık + kapak yazısı `title.py` ile denetlenir. Kapak görseli videodan seçilen bir kare + yazı. | yt-package |
| 5 | `seo` | Açıklama (kaynaklar ve Pixabay katkıları dahil), etiketler, bölümler (`chapters.py`). | yt-seo, yt-chapters |
| 6 | `upload` | YouTube'a gizli yükleme. *(Henüz kurulmadı: kullanıcının YouTube izni bekleniyor.)* | - |

## Hedef uzunluklar

- Uzun video: 6-10 dk (yaklaşık 700-1200 kelime; ~5.000-8.500 karakter).
- Shorts: 30-55 sn, her biri uzun videonun kendi içinde anlamlı 2-3 sahnesi.
- Deneme videosu: 1-2 dk.
