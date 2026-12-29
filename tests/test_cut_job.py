import unittest

from core.cut_job import CutJobOptions, prepare_cut_job


class CutJobTests(unittest.TestCase):
    def test_repeat_and_spacing_respect_start_position(self) -> None:
        path = [(0, 0), (10, 0), (10, 5), (0, 5), (0, 0)]
        job = prepare_cut_job(
            [path],
            CutJobOptions(
                media_width_mm=100,
                media_height_mm=50,
                position_x_mm=5,
                position_y_mm=7,
                copies_x=2,
                copies_y=2,
                spacing_x_mm=3,
                spacing_y_mm=4,
                optimize_order=False,
                interior_first=False,
            ),
        )
        self.assertEqual(job.copies, 4)
        self.assertEqual((job.width_mm, job.height_mm), (23, 14))
        starts = {(round(path[0][0], 5), round(path[0][1], 5)) for path in job.paths_mm}
        self.assertEqual(starts, {(5, 7), (18, 7), (5, 16), (18, 16)})

    def test_rotation_mirror_and_origin_are_applied(self) -> None:
        path = [(10, 10), (30, 10), (30, 20), (10, 20), (10, 10)]
        job = prepare_cut_job(
            [path],
            CutJobOptions(
                media_width_mm=100,
                media_height_mm=60,
                origin="bottom-right",
                rotation_degrees=90,
                mirror_horizontal=True,
                position_x_mm=5,
                position_y_mm=5,
                optimize_order=False,
                interior_first=False,
            ),
        )
        self.assertEqual((job.width_mm, job.height_mm), (10, 20))
        self.assertTrue(all(0 <= x <= 100 and 0 <= y <= 60 for p in job.paths_mm for x, y in p))
        self.assertEqual(job.paths_mm[0][0], (85, 35))

    def test_closed_paths_receive_requested_overcut(self) -> None:
        path = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
        job = prepare_cut_job(
            [path],
            CutJobOptions(
                media_width_mm=100,
                media_height_mm=100,
                position_x_mm=20,
                position_y_mm=20,
                overcut_mm=2,
                optimize_order=False,
                interior_first=False,
            ),
        )
        self.assertEqual(len(job.paths_mm[0]), len(path) + 1)
        self.assertAlmostEqual(job.paths_mm[0][-1][0], 20)
        self.assertAlmostEqual(job.paths_mm[0][-1][1], 18)

    def test_job_that_exceeds_media_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "outside"):
            prepare_cut_job(
                [[(0, 0), (10, 0), (10, 10)]],
                CutJobOptions(
                    media_width_mm=20,
                    media_height_mm=20,
                    position_x_mm=15,
                    position_y_mm=5,
                ),
            )

    def test_interior_first_sorts_nested_closed_paths(self) -> None:
        outer = [(0, 0), (30, 0), (30, 30), (0, 30), (0, 0)]
        inner = [(10, 10), (20, 10), (20, 20), (10, 20), (10, 10)]
        job = prepare_cut_job(
            [outer, inner],
            CutJobOptions(
                media_width_mm=100,
                media_height_mm=100,
                position_x_mm=10,
                position_y_mm=10,
                optimize_order=False,
                interior_first=True,
            ),
        )
        self.assertEqual(job.paths_mm[0][0], (20, 20))
        self.assertEqual(job.paths_mm[1][0], (10, 10))


if __name__ == "__main__":
    unittest.main()
