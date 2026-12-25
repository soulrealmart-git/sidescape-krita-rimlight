try:
    import krita
except ImportError:  # core.py can then be tested with a plain Python
    krita = None

if krita:
    from .window import RimLightExtension

    app = krita.Krita.instance()
    app.addExtension(RimLightExtension(app))
