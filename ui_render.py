from pathlib import Path
import base64
def render_html(root):
    root=Path(root)
    def uri(name,mime):
        return 'data:'+mime+';base64,'+base64.b64encode((root/'assets'/name).read_bytes()).decode('ascii')
    css=(root/'ui/style.css').read_text(encoding='utf-8').replace('__FONT_REGULAR__',uri('Inter-Regular.ttf','font/ttf')).replace('__FONT_BOLD__',uri('Inter-Bold.ttf','font/ttf'))
    return (root/'ui/index.html').read_text(encoding='utf-8').replace('__CSS__',css).replace('__ICON__',uri('icon-small.png','image/png')).replace('__JS__',(root/'ui/app.js').read_text(encoding='utf-8'))
