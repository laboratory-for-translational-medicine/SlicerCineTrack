"""
Tests of the reader for files that hold a whole series of images.

Needs only NumPy and SimpleITK: python -m unittest discover -s Track/Testing/Python
"""

import os
import sys
import tempfile
import unittest

import numpy as np
import SimpleITK as sitk

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from CineTrackLib.series import readSeries, seriesLayout

SPACING, ORIGIN = (2.0, 3.0, 4.0), (10.0, -20.0, 30.0)
VOLUMES = np.random.default_rng(0).integers(0, 1000, (5, 4, 6, 7), dtype=np.int16)  # time, z, y, x


class SeriesTest(unittest.TestCase):

  def setUp(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.folder = folder.name

  def write(self, image, name):
    path = os.path.join(self.folder, name)
    sitk.WriteImage(image, path)
    return path

  def assertSeries(self, path, layout, arrays):
    self.assertEqual(seriesLayout(path), layout)
    images = readSeries(path)
    self.assertEqual(len(images), len(arrays))
    for image, array in zip(images, arrays):
      np.testing.assert_array_equal(sitk.GetArrayFromImage(image), array)
      np.testing.assert_allclose(image.GetSpacing(), SPACING, rtol=1e-6)
      np.testing.assert_allclose(image.GetOrigin(), ORIGIN, rtol=1e-6)

  def test_fourDimensions(self):
    image = sitk.JoinSeries([self.volume(array) for array in VOLUMES])
    for name in ("ct.nii.gz", "ct.mha"):
      with self.subTest(name):
        self.assertSeries(self.write(image, name), "time", VOLUMES)

  def test_slicerSequence(self):
    """Slicer writes one value per time point in each voxel."""
    image = sitk.Compose([self.volume(array) for array in VOLUMES])
    self.assertSeries(self.write(image, "ct.seq.nrrd"), "time", VOLUMES)

  def test_slicesOverTime(self):
    path = self.write(self.volume(VOLUMES[0]), "cine.mha")
    self.assertSeries(path, "slices", [plane[None] for plane in VOLUMES[0]])

  def test_oneImage(self):
    plane = self.volume(VOLUMES[0][:1])
    self.assertEqual(seriesLayout(self.write(plane, "plane.mha")), "image")
    colors = sitk.Compose([sitk.Cast(plane, sitk.sitkUInt8)] * 3)
    self.assertEqual(seriesLayout(self.write(colors, "colors.mha")), "image")
    unknown = os.path.join(self.folder, "unknown.mha")
    open(unknown, "w").close()
    self.assertEqual(seriesLayout(unknown), "image")

  def volume(self, array):
    image = sitk.GetImageFromArray(array)
    image.SetSpacing(SPACING)
    image.SetOrigin(ORIGIN)
    return image


if __name__ == "__main__":
  unittest.main()
