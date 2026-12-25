try:
    import krita
except ImportError:  # core.py can then be tested with a plain Python
    krita = None

if krita:
    from .window import DOCKER_ID, RimLightDocker, RimLightExtension

    app = krita.Krita.instance()
    app.addExtension(RimLightExtension(app))
    app.addDockWidgetFactory(krita.DockWidgetFactory(DOCKER_ID, krita.DockWidgetFactoryBase.DockRight, RimLightDocker))
