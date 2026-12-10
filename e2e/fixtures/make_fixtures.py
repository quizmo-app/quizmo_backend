"""Génère les images de test (non versionnées si lourdes) : uv run --with pillow python e2e/fixtures/make_fixtures.py"""
import io
from pathlib import Path
from PIL import Image
from PIL.PngImagePlugin import PngInfo

d = Path(__file__).parent
def png(taille=None):
    def build(n):
        buf = io.BytesIO(); info = PngInfo(); info.add_text("pad", "x" * n)
        Image.new("RGB", (8, 8), "purple").save(buf, "PNG", pnginfo=info); return buf.getvalue()
    if taille is None: return build(0)
    b = build(taille); b = build(taille + (taille - len(b))); return build(taille + (taille - len(b)) ) if len(b) != taille else b
for nom, t in (("png_1mo", 1_000_000), ("png_5mo_pile", 5 * 1024 * 1024), ("png_5mo_plus1", 5 * 1024 * 1024 + 1)):
    data = png(t)
    assert len(data) == t, (nom, len(data), t)
    (d / f"{nom}.png").write_bytes(data)
(d / "petite.png").write_bytes(png())
(d / "tronque.png").write_bytes(png()[:60])
(d / "faux.png").write_bytes(b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 200)  # en-tête d'exécutable renommé .png
for ext, fmt in (("jpg", "JPEG"), ("webp", "WEBP"), ("gif", "GIF")):
    Image.new("RGB", (8, 8), "teal").save(d / f"image.{ext}", fmt)
(d / "image.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="orange"/></svg>')
(d / "script.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="red"/><script>window.__pwned = true; document.title = "PWNED"</script></svg>')
(d / "document.pdf").write_bytes(Path(d / "c10p.pdf").read_bytes() if (d / "c10p.pdf").exists() else b"%PDF-1.4\n%%EOF\n")
print(sorted(p.name for p in d.iterdir()))
