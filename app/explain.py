"""Plain-English, 5-point explanations built from the REAL engine output (nothing is hard-coded as a result)."""

LABEL = {"good": "Looks normal", "info": "Unclear", "warn": "Suspicious", "alert": "High risk"}
NEXT = {
    "good": "No action is needed for this test. Still check the other tests, because one clean result does not prove an image is genuine.",
    "info": "Treat this as unclear. Try to get the original file from the person or site that shared it, and test that copy.",
    "warn": "Look at the heat map for the exact area, compare with the other tests, and ask where the file came from.",
    "alert": "Do not rely on this file until its source is checked. Open the Digital Origin Tracer to look for earlier copies and the source.",
}
T = {
    "metadata": dict(
        does="It reads the hidden information stored inside the file, such as camera model, dates, editing software and AI-tool tags.",
        good="The file information looks normal for a photo, so nothing here points to editing or AI creation.",
        info="Some information is missing or unusual. This happens with edited files, but also with images sent through chat apps or social media.",
        bad="The file carries signs of editing software or an AI tool, so it was probably not a straight camera photo.",
        limit="Metadata is easy to remove or fake, and many apps strip it. Missing data is a weak clue and present data is only a claim."),
    "filecheck": dict(
        does="It checks the file's real format, looks for extra hidden bytes after the image, and estimates the JPEG save quality.",
        good="The file type matches its name and nothing extra is attached to it.",
        info="The file is a little unusual (for example very low JPEG quality), which makes other tests less reliable.",
        bad="The file name does not match its real type, or extra data is attached after the image. Someone may have renamed, converted or modified it.",
        limit="Odd file structure can come from harmless tools too. This test cannot see what is inside the pixels."),
    "ela": dict(
        does="It saves the image again as a JPEG and compares it with the original. Areas that were edited often change by a different amount.",
        good="All parts of the image react in a similar way, which is what an untouched image usually does.",
        info="Some areas react differently. This can be caused by sharp edges, text or bright patches, not only by editing.",
        bad="Some regions react very differently from the rest. That is a common sign of pasted or retouched areas.",
        limit="It works best on JPEG files. Screenshots, PNG files and images saved many times can give false alarms."),
    "noise": dict(
        does="Every camera adds a tiny grain called noise. This test checks whether the grain is the same everywhere in the image.",
        good="The grain pattern is even across the whole image, as expected from one camera.",
        info="The grain changes a bit between areas. Different lighting or smooth surfaces such as sky can do this.",
        bad="The grain changes sharply between regions, which suggests parts of the image came from different sources.",
        limit="Heavy compression, smoothing filters and night photos can hide or fake noise differences."),
    "spectral": dict(
        does="It looks at the image's fine patterns in the frequency domain (an FFT). AI generators often leave regular repeating marks there.",
        good="The pattern is smooth and natural, with no repeating marks that point to AI generation.",
        info="The image has unusually little fine detail, so it has been smoothed or processed heavily.",
        bad="Repeating marks were found that are typical of AI generation or resized content.",
        limit="Resizing, sharpening and compression can create similar marks, and newer AI tools may leave none."),
    "copymove": dict(
        does="It splits the image into small blocks and looks for blocks that appear twice, which would mean part of the image was copied.",
        good="No copied regions were found.",
        info="A few similar blocks exist. This often happens with repeating patterns such as bricks, leaves or windows.",
        bad="A group of blocks repeats at the same distance and direction, which strongly suggests a region was cloned.",
        limit="Natural repeating textures cause false alarms, and a clone that was rotated, resized or blurred can be missed."),
    "synthetic": dict(
        does="It measures statistics such as noise level, sharpness, colour variety and image size, which tend to differ in AI-made images.",
        good="The statistics look like those of a normal camera image.",
        info="A few statistics look unusual, but not enough to point in one direction.",
        bad="Several statistics match AI-made images (very clean pixels, typical generator sizes).",
        limit="Without a trained deep model this is only a rough hint. Clean, smooth real photos can score high, and good AI images can score low."),
}


def band(score):
    return "good" if score < 30 else "info" if score < 50 else "warn" if score < 70 else "alert"


def _pt(label, text):
    return {"label": label, "text": text}


def engine(e):
    t, b = e.get("explain") or T[e["id"]], band(e["score"])
    pick = sorted(e["findings"], key=lambda f: {"alert": 0, "warn": 1, "good": 2, "info": 3}[f["level"]])[:2]
    found = f"Score {e['score']:.0f} out of 100 ({LABEL[b]}). " + " ".join(f["text"] for f in pick)
    meaning = t["good"] if b == "good" else t["info"] if b == "info" else t["bad"]
    sure = f"Confidence in this test is {e['confidence'] * 100:.0f}%. {t['limit']}"
    return {"title": e["name"], "level": b, "score": e["score"], "points": [
        _pt("What this test does", t["does"]), _pt("What it found in this file", found),
        _pt("What that means", meaning), _pt("How sure we are", sure), _pt("What to do next", NEXT[b])]}


def overall(r):
    b = band(r["score"])
    means = {"good": "Most tests found nothing worrying. The image is probably untouched, but this is not a guarantee.",
             "info": "The tests did not agree or the signals were weak. No clear conclusion can be drawn.",
             "warn": "Several tests found signs of editing. The image was probably changed in some way.",
             "alert": "At least one strong signal was found, such as an AI tag or a cloned region. Treat the image as high risk."}
    return {"title": "Overall verdict", "level": b, "score": r["score"], "points": [
        _pt("What this is", f"VeriScope runs {len(r['engines'])} separate tests and combines them into one score from 0 (nothing suspicious) to 100 (very suspicious)."),
        _pt("What it found in this file", r["summary"]), _pt("What that means", means[b]),
        _pt("How sure we are", f"Overall confidence is {r['confidence']}%. A score is a lead for a human investigator. It is not proof that an image is real or fake."),
        _pt("What to do next", NEXT[b])]}


def heatmaps(r):
    names = [e["name"] for e in r["engines"] if e.get("has_visual")]
    if not names:
        return {"title": "Heatmaps", "level": "info", "score": None, "points": [
            _pt("What this is", "For video and audio the main picture is the timeline, not a heatmap."),
            _pt("How to read it", "The line shows how much the picture (or sound) changes over time. Coloured markers show moments that checks flagged."),
            _pt("What the colours mean", "Red markers: several checks agree. Amber: one check flagged it. Blue: a normal cut."),
            _pt("How sure we are", "Markers are leads. Click one to jump there and watch or listen yourself."),
            _pt("What to do next", "Open each flagged moment in the player and judge it with your own eyes and ears.")]}
    return {"title": "Heatmaps", "level": "info", "score": None, "points": [
        _pt("What this is", "Heatmaps are coloured pictures that show WHERE in the picture a test noticed something."),
        _pt("What is available here", "Maps for: " + ", ".join(names) + ". Use the tabs and the slider to fade between the map and the original."),
        _pt("How to read the colours", "Blue means normal. Yellow and red mean the test noticed something odd in that area."),
        _pt("How sure we are", "Bright areas are leads, not proof. Sharp edges, text and bright spots often glow even in untouched images."),
        _pt("What to do next", "Check whether the bright area covers something that matters (a face, a number, an object) and compare it across the maps.")]}


def why(r):
    top = sorted(r["engines"], key=lambda e: -e["contribution"])[:3]
    low = [e["name"] for e in r["engines"] if e["confidence"] < 0.5]
    return {"title": "Why this score?", "level": band(r["score"]), "score": r["score"], "points": [
        _pt("How the score is built", "Each test gives its own score. VeriScope multiplies it by the test's importance (weight) and how sure the test is (confidence), then combines them."),
        _pt("Biggest contributors", "; ".join(f"{e['name']} ({e['contribution']}% of the verdict, own score {e['score']:.0f})" for e in top) + "."),
        _pt("Strong signals count extra", "If one test finds a very strong signal, such as an AI tag in the metadata, it cannot be averaged away by the other tests."),
        _pt("Tests that are less certain", (", ".join(low) + " had low confidence, so they count less.") if low else "All tests had reasonable confidence for this file type."),
        _pt("What could change the result", "Getting the original file (not a screenshot or chat copy) can change the score a lot, because compression and stripped metadata remove clues.")]}


def build(r):
    out = {e["id"]: engine(e) for e in r["engines"]}
    out.update(overall=overall(r), heat=heatmaps(r), why=why(r))
    return out
