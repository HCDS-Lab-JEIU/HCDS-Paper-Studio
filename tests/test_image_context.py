import unittest
from copy import deepcopy

from folio.assistant.image_context import all_images, propose


def image(i, name=None):
    return dict(id=i, name=name or f"plot-{i}.png", thumb=b"thumbnail")


class ImageContextTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(id=1, role="user", file="main.tex",
                 images=[image(11, "Image/Fig.png"), image(12, "둘.png")]),
            dict(id=2, role="assistant", file="main.tex", images=[image(32)]),
            dict(id=3, role="system", images=[image(33)]),
            dict(id=4, role="user", file="section.tex",
                 images=[image(i) for i in range(13, 17)]),
        ]

    def pick(self, text="", current=(), excluded=()):
        return [im["number"] for im in propose(self.rows, text, current, set(excluded))]

    def test_order_metadata_and_limits(self):
        original = deepcopy(self.rows)
        images = all_images(self.rows)
        self.assertEqual(images[0], dict(image(11, "Image/Fig.png"), number=1,
                                         file="main.tex", message_id=1))
        self.assertEqual(self.pick(), [3, 4, 5, 6])
        self.assertEqual(self.pick("#1", [image(99)], [16]), [1, 4, 5])
        self.assertEqual(self.pick("#1", [image(99)]*4), [])
        self.assertEqual(self.pick("그림 1", excluded=[11, 14, 16]), [2, 3, 5])
        self.assertEqual(self.rows, original)
        self.assertEqual(propose([], "그림 1", [], set()), [])

    def test_number_and_name_references(self):
        for text in ("첫 번째 그림", "첫째 사진", "1번 이미지", "이미지 1", "#1",
                     "first image", "Fig. 1", "FIG.png를", r"Image\Fig.png"):
            with self.subTest(text=text):
                self.assertEqual(self.pick(text), [1, 4, 5, 6])
        self.assertEqual(self.pick("두번째 그림과 #1 비교"), [1, 2, 5, 6])
        self.assertEqual(self.pick("둘.png로"), [2, 4, 5, 6])
        self.assertEqual(self.pick("Fig.png.old, Other/Fig.png, Not-Fig.png, #11"),
                         [3, 4, 5, 6])

    def test_recalled_ids_survive_reload_without_renumbering(self):
        self.rows.extend([dict(role="user", images=[], recalled=[11, 14, 15, 16]),
                          dict(role="assistant", recalled=[12, 999])])
        self.rows = deepcopy(self.rows)
        self.assertEqual(len(all_images(self.rows)), 6)
        self.assertEqual(self.pick("조금 더 설명해 줘"), [1, 4, 5, 6])
        self.assertEqual(self.pick("#2"), [2, 4, 5, 6])

    def test_same_filename_can_mean_different_versions(self):
        self.rows[0]["images"][1]["name"] = "Image/Fig.png"
        self.assertEqual(self.pick("Fig.png", [image(99, "Image/Fig.png")]), [1, 2, 6])
        self.assertEqual(self.pick("Fig.png", [image(11, "Image/Fig.png")]), [2, 5, 6])
