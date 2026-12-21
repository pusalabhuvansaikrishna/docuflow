"""Signature Studio: handwritten signature generation, drawing data, storage, export and placement.

This package is UI-independent (no Qt imports) so the engine can be tested and improved on its own:

    model      data classes: strokes, styles, editor layers, saved records
    glyphs     single-stroke handwriting skeletons for Latin letters, digits and accents
    geometry   splines, resampling, smooth noise, 2-D affine transforms
    generator  name-based and abstract signature synthesis (seeded, 8-12 variations)
    outline    variable-width stroke outlines as filled polygons (one geometry for every backend)
    render     SVG text and transparent PNG (Pillow, supersampled) output, raster compositing
    library    the local "My Signatures" store (JSON files in the app data folder)
    compose    applying signature layers to images and PDF pages
    service    validated entry points used by the UI (the in-process equivalent of an HTTP API)

Signatures created here are pictures of handwriting. They are not identity verification and not a
certificate-based (cryptographic) digital signature.
"""
