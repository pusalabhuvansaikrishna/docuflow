"""PDF password protection, unlocking (with the correct password only) and inspection."""
from __future__ import annotations

import secrets

import pikepdf

from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import human_size, output_name
from docuflow.engines.pdf_engine import PDF_LOCK, is_scanned_page, pymupdf


def _open(src, password=""):
    try:
        return pikepdf.open(src, password=password or "")
    except pikepdf.PasswordError:
        raise
    except Exception as exc:
        raise ProcessingError(f"{src.name}: the PDF could not be opened - it appears to be damaged ({exc}).") from exc


def protect(ctx, inputs):
    src = inputs[0]
    user_pw = ctx.opt("user_password", "")
    owner_pw = ctx.opt("owner_password", "")
    if not user_pw:
        raise ProcessingError("Enter a password required to open the document.")
    if len(user_pw) < 4:
        raise ProcessingError("Use a password with at least 4 characters.")
    generated_owner = False
    if not owner_pw:
        owner_pw = secrets.token_urlsafe(24)
        generated_owner = True
    printing = ctx.opt("allow_print", "high")
    allow_copy = bool(ctx.opt("allow_copy", True))
    allow_modify = bool(ctx.opt("allow_modify", False))
    allow_annot = bool(ctx.opt("allow_annotate", True))
    try:
        pdf = _open(src)
    except pikepdf.PasswordError:
        raise ProcessingError(f"{src.name} is already password-protected. Unlock it first.")
    with pdf:
        if pdf.is_encrypted:
            raise ProcessingError(f"{src.name} already has encryption/permission restrictions. Unlock it first.")
        perms = pikepdf.Permissions(
            accessibility=True, extract=allow_copy, modify_annotation=allow_annot,
            modify_assembly=allow_modify, modify_form=allow_annot or allow_modify, modify_other=allow_modify,
            print_lowres=printing != "none", print_highres=printing == "high",
        )
        aes256 = ctx.opt("encryption", "aes256") == "aes256"
        enc = pikepdf.Encryption(user=user_pw, owner=owner_pw, allow=perms, R=6 if aes256 else 4, aes=True)
        out = ctx.stage(output_name(src, "protected", ".pdf"))
        pdf.save(out, encryption=enc)
    # Verify: must not open without the password, must open with it.
    try:
        pikepdf.open(out).close()
        raise ProcessingError("Verification failed: the protected file opened without a password.")
    except pikepdf.PasswordError:
        pass
    pikepdf.open(out, password=user_pw).close()
    ctx.report(f"Encrypted with {'AES-256' if aes256 else 'AES-128'}; verified that the password is required.")
    ctx.report("Permissions: printing " + {"high": "allowed", "low": "low quality only", "none": "blocked"}[printing]
               + f", copying {'allowed' if allow_copy else 'blocked'}, editing {'allowed' if allow_modify else 'blocked'}"
               + f", comments {'allowed' if allow_annot else 'blocked'}.")
    if generated_owner:
        ctx.report("No owner password was given, so a random one was generated (not stored). "
                   "Permissions can be removed later only by unlocking with the open password in this app.")
    return [out]


def unlock(ctx, inputs):
    src = inputs[0]
    password = ctx.opt("password", "")
    try:
        pdf = _open(src, password)
    except pikepdf.PasswordError:
        raise ProcessingError("Incorrect password. The PDF was not modified." if password
                              else "This PDF requires a password. Enter it to unlock the file.")
    with pdf:
        if not pdf.is_encrypted:
            raise ProcessingError(f"{src.name} is not encrypted - there is nothing to unlock.")
        owner_ok = getattr(pdf, "owner_password_matched", False)
        user_ok = getattr(pdf, "user_password_matched", False)
        allow = pdf.allow
        fully_permitted = all(getattr(allow, k) for k in (
            "extract", "modify_annotation", "modify_assembly", "modify_form", "modify_other",
            "print_lowres", "print_highres"))
        if not owner_ok:
            if not password or not user_ok:
                raise ProcessingError(
                    "This PDF has owner restrictions. Enter the owner (permissions) password to remove them; "
                    "Docuflow does not bypass unknown passwords.")
            if not fully_permitted:
                raise ProcessingError(
                    "This password opens the document, but its permission restrictions are protected by a "
                    "separate owner password. Enter the owner password to remove all protection.")
        out = ctx.stage(output_name(src, "unlocked", ".pdf"))
        pdf.save(out, encryption=False)
    with pikepdf.open(out) as check:
        if check.is_encrypted:
            raise ProcessingError("Verification failed: the output is still encrypted.")
    ctx.report("Password protection removed; verified that the output opens without a password.")
    return [out]


def info(ctx, inputs):
    src = inputs[0]
    lines = [f"File: {src.name} ({human_size(src.stat().st_size)})"]
    try:
        with pikepdf.open(src) as pdf:
            encrypted = pdf.is_encrypted
            lines.append(f"PDF version: {pdf.pdf_version}")
            if encrypted:
                e = pdf.encryption
                lines.append(f"Encryption: yes - owner restrictions only (opens without a password), "
                             f"method {e.stream_method.name if hasattr(e.stream_method, 'name') else e.stream_method}")
                a = pdf.allow
                lines.append("Permissions: " + ", ".join(
                    f"{label} {'yes' if getattr(a, k) else 'no'}" for k, label in
                    (("print_highres", "print"), ("extract", "copy"), ("modify_other", "edit"),
                     ("modify_annotation", "comment"))))
            else:
                lines.append("Encryption: none")
    except pikepdf.PasswordError:
        lines.append("Encryption: yes - a password is required to open this document")
        for line in lines:
            ctx.report(line)
        return []
    except Exception as exc:
        raise ProcessingError(f"{src.name}: the PDF could not be read ({exc}).") from exc

    with PDF_LOCK:
        doc = pymupdf.open(src)
        try:
            meta = doc.metadata or {}
            lines.append(f"Pages: {doc.page_count}")
            if doc.page_count:
                r = doc[0].rect
                lines.append(f"Page size (first page): {r.width / 72 * 25.4:.0f} x {r.height / 72 * 25.4:.0f} mm")
            for key in ("title", "author", "subject", "creator", "producer"):
                if meta.get(key):
                    lines.append(f"{key.capitalize()}: {meta[key]}")
            check = min(doc.page_count, 50)
            scanned = sum(1 for i in range(check) if is_scanned_page(doc[i]))
            if scanned == 0:
                lines.append("Scanned pages: none detected (text is selectable)")
            else:
                lines.append(f"Scanned pages: {scanned} of {check} checked pages appear to be scanned images - "
                             "use OCR to make them searchable")
            lines.append(f"Bookmarks: {len(doc.get_toc())}")
            fonts = {f[3] for i in range(check) for f in doc.get_page_fonts(i)}
            if fonts:
                lines.append(f"Fonts: {len(fonts)} ({', '.join(sorted(fonts)[:6])}{'...' if len(fonts) > 6 else ''})")
        finally:
            doc.close()
    for line in lines:
        ctx.report(line)
    return []
