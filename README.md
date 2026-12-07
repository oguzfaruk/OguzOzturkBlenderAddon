# Toolkit

Kişisel Blender araç seti (Blender 4.2+). N paneli > **Toolkit** sekmesi.

## Blender'a kurulum (bir kerelik)

1. *Edit > Preferences > Get Extensions* > sağ üstteki **Repositories** açılır menüsü > **+ > Add Remote Repository**
2. URL: `https://<github-kullanıcı-adı>.github.io/<repo-adı>/index.json`
3. **Check for Updates on Startup** kutusunu işaretle
4. Listede **Toolkit**'i bul > **Install**

Güncelleme: Blender açılışta yeni sürümü görür, *Get Extensions* sayfasında **Update**'e basman yeterli.

## Yayınlama nasıl çalışıyor

`main` dalına her push'ta GitHub Actions `build.py`'yi çalıştırır, zip ve `index.json` dosyalarını GitHub Pages'e yükler.
Version'ın patch hanesi otomatik olarak run numarası olur (`0.1.<n>`), yani elle version artırmaya gerek yok.

İlk kurulumda: repo > *Settings > Pages > Build and deployment > Source* = **GitHub Actions**.

## Yapı

```
toolkit/              addon kaynağı (manifest, core, ui, features)
  features/           her başlık bir dosya; sıra features/__init__.py içinde
build.py              zip + index.json üretir (Python 3.11+)
.github/workflows/    otomatik yayınlama
```
