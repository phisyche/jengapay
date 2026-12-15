"""Bundle the web app + in-browser demo backend into one self-contained page (for the shared demo)."""
import pathlib
w = pathlib.Path(__file__).parent / "web"
css, demo, app = (w / "style.css").read_text(), (w / "demo.js").read_text(), (w / "app.js").read_text()
fonts = '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=Inter:wght@400;500;600&display=swap">'
page = f'''<title>JengaPay</title>
<meta name="claude:viewport-fit-sides" content="cover">
{fonts}
<style>
{css}
</style>
<div id="app"></div>
<script>
{demo.replace("</script>", "<\\/script>")}
</script>
<script>
{app.replace("</script>", "<\\/script>")}
</script>
'''
out = pathlib.Path(__file__).parent / "dist"
out.mkdir(exist_ok=True)
(out / "demo_page.html").write_text(page)
(out / "demo_test.html").write_text("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'></head><body>" + page + "</body></html>")
print("bytes", len(page))
