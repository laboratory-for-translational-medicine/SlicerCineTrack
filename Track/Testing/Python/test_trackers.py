"""
Tests of the tracking algorithms on generated images with known motion.

Needs only NumPy and SimpleITK: python -m unittest discover -s Track/Testing/Python
"""

import os
import sys
import unittest

import numpy as np
import SimpleITK as sitk

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from CineTrackLib.problem import TrackingCancelled, TrackingError, TrackingProblem
from CineTrackLib.trackers import ImageRegistration, NoTracking, TemplateMatching, Tracker, \
  availableTrackers, correlationMap, registerTracker

CENTER = np.array([10.0, -20.0, 30.0])  # of the target, in mm
SAGITTAL, CORONAL, AXIAL = 0, 1, 2
# Index axes in space, one column each, as scanners write them. The normal is the last axis
PLANE_DIRECTIONS = {
  SAGITTAL: (0, 0, -1, 1, 0, 0, 0, -1, 0),
  CORONAL: (1, 0, 0, 0, 0, 1, 0, -1, 0),
  AXIAL: (1, 0, 0, 0, 1, 0, 0, 0, 1)}


def makeVolume(translation=(0, 0, 0), noise=0.0, targetVisible=True, seed=0, spacing=(2, 2, 3),
               inverted=False):
  """A bright, uneven ellipsoid that moves in front of a still, textured background."""
  size = [int(120 / s) for s in spacing]
  origin = CENTER - 60
  z, y, x = np.meshgrid(*[origin[i] + spacing[i] * np.arange(size[i]) for i in (2, 1, 0)],
                        indexing="ij")
  values = 10 * np.sin(x / 7) * np.cos(y / 9) * np.sin(z / 8)
  if targetVisible:
    p = [v - c - t for v, c, t in zip((x, y, z), CENTER, translation)]
    inside = (p[0] / 14) ** 2 + (p[1] / 11) ** 2 + (p[2] / 13) ** 2 < 1
    texture = 20 * np.sin(p[0] / 3) + 20 * np.cos(p[1] / 4 + p[2] / 5)
    texture = -100 - texture if inverted else 100 + texture
    values = np.where(inside, texture, values)
  values = values + np.random.default_rng(seed).normal(0, noise, values.shape)
  image = sitk.GetImageFromArray(values.astype(np.float32))
  image.SetSpacing([float(s) for s in spacing])
  image.SetOrigin(origin.tolist())
  return image


def makeTarget(like, translation=(0, 0, 0)):
  size = like.GetSize()
  k, j, i = np.meshgrid(*[np.arange(size[a]) for a in (2, 1, 0)], indexing="ij")
  directions = np.array(like.GetDirection()).reshape(3, 3)
  index = np.stack([i, j, k], -1) * np.array(like.GetSpacing())
  p = index @ directions.T + np.array(like.GetOrigin()) - CENTER - translation
  target = (p[..., 0] / 14) ** 2 + (p[..., 1] / 11) ** 2 + (p[..., 2] / 13) ** 2 < 1
  image = sitk.GetImageFromArray(target.astype(np.uint8))
  image.CopyInformation(like)
  return image


def cutPlane(volume, direction, thickness=4.0):
  plane = sitk.Image(50, 50, 1, sitk.sitkFloat32)
  plane.SetSpacing((2.0, 2.0, thickness))
  plane.SetDirection(PLANE_DIRECTIONS[direction])
  middle = np.array(plane.TransformContinuousIndexToPhysicalPoint((24.5, 24.5, 0)))
  plane.SetOrigin((CENTER - middle).tolist())
  return sitk.Resample(volume, plane, sitk.Transform(), sitk.sitkLinear)


def breathing(count):
  phase = np.arange(count) / 4
  return np.stack([1.5 * np.sin(phase), -3 * np.sin(phase), 9 * np.sin(phase)], axis=1)


def errors(result, motion):
  return np.linalg.norm(result.translations - motion, axis=1)


ALGORITHMS = (TemplateMatching, ImageRegistration)


class TrackerTest(unittest.TestCase):

  def test_volumes(self):
    motion = breathing(8)
    frames = [makeVolume(t, noise=5, seed=i) for i, t in enumerate(motion)]
    problem = TrackingProblem(frames, makeTarget(frames[0]))
    for algorithm in ALGORITHMS:
      with self.subTest(algorithm.name):
        self.assertLess(errors(algorithm().track(problem), motion).max(), 1.0)

  def test_onePlaneDirection(self):
    motion = breathing(20) * (0, 1, 1)
    frames = [cutPlane(makeVolume(t, noise=5, seed=i), SAGITTAL) for i, t in enumerate(motion)]
    problem = TrackingProblem(frames, makeTarget(frames[0]))
    for algorithm in ALGORITHMS:
      with self.subTest(algorithm.name):
        result = algorithm().track(problem)
        self.assertLess(errors(result, motion).max(), 1.0)
        self.assertFalse(result.lowScore.any())

  def test_alternatingPlanes(self):
    """The target is outlined on the volume, and is already somewhere else in the first image."""
    motion = breathing(24) + (3, -5, 7)
    volume = makeVolume()
    frames = [cutPlane(makeVolume(t, noise=5, seed=i), (SAGITTAL, CORONAL)[i % 2])
              for i, t in enumerate(motion)]
    problem = TrackingProblem(frames, makeTarget(volume), referenceVolume=volume)
    for algorithm in ALGORITHMS:
      with self.subTest(algorithm.name):
        found = errors(algorithm().track(problem), motion)
        self.assertLess(found.mean(), 1.0)
        self.assertLess(found.max(), 2.0)

  def test_startInTheMiddle(self):
    motion = breathing(16)
    frames = [makeVolume(t) for t in motion]
    result = TemplateMatching().track(
      TrackingProblem(frames, makeTarget(frames[7], motion[7]), startIndex=7))
    np.testing.assert_array_equal(result.translations[7], (0, 0, 0))
    self.assertLess(errors(result, motion - motion[7]).max(), 1.0)

  def test_correctedStartPosition(self):
    """The user's start position is kept, and the later positions follow from it."""
    motion = breathing(12)
    volume = makeVolume()
    planes = [cutPlane(makeVolume(t), (SAGITTAL, CORONAL)[i % 2]) for i, t in enumerate(motion)]
    correction = np.array([2.0, 0.0, -3.0])
    result = TemplateMatching().track(TrackingProblem(
      planes, makeTarget(volume), referenceVolume=volume, corrections={0: correction}))
    np.testing.assert_allclose(result.translations[0], correction, atol=0.3)
    self.assertLess(errors(result, motion + correction).max(), 2.0)

  def test_correctedImage(self):
    """After a correction, the images near it are found although the target looks different there."""
    motion = breathing(20) * (0, 1, 1)
    changed = np.arange(20) >= 10
    frames = [cutPlane(makeVolume(t, 5, seed=i), SAGITTAL) for i, t in enumerate(motion)]
    other = [cutPlane(makeVolume(t, 5, seed=i, inverted=True), SAGITTAL) for i, t in enumerate(motion)]
    frames = [b if late else a for a, b, late in zip(frames, other, changed)]
    target = makeTarget(frames[0])
    before = TemplateMatching().track(TrackingProblem(frames, target))
    self.assertGreater(errors(before, motion)[changed].max(), 3.0)
    after = TemplateMatching().track(TrackingProblem(frames, target, corrections={14: motion[14]}))
    np.testing.assert_allclose(after.translations[14], motion[14])
    self.assertLess(errors(after, motion).max(), 1.0)

  def test_correctionsWithAReferenceVolume(self):
    motion = breathing(24) + (3, -5, 7)
    volume = makeVolume()
    frames = [cutPlane(makeVolume(t, noise=5, seed=i), (SAGITTAL, CORONAL)[i % 2])
              for i, t in enumerate(motion)]
    result = TemplateMatching().track(TrackingProblem(
      frames, makeTarget(volume), referenceVolume=volume, corrections={9: motion[9], 16: motion[16]}))
    np.testing.assert_allclose(result.translations[[9, 16]], motion[[9, 16]])
    self.assertLess(errors(result, motion).mean(), 1.0)

  def test_targetDisappears(self):
    """Images without the target are marked, and the target is found again after them."""
    motion = breathing(20) * (0, 1, 1)
    missing = np.isin(np.arange(20), (8, 9, 10))
    frames = [cutPlane(makeVolume(t, 5, not gone, i), SAGITTAL)
              for i, (t, gone) in enumerate(zip(motion, missing))]
    result = TemplateMatching().track(TrackingProblem(frames, makeTarget(frames[0])))
    np.testing.assert_array_equal(result.lowScore, missing)
    self.assertLess(errors(result, motion)[~missing].max(), 1.0)

  def test_targetNearImageBorder(self):
    motion = np.array([(0, 0, 3.0 * i) for i in range(6)])
    frames = [sitk.RegionOfInterest(makeVolume(t), (60, 60, 26), (0, 0, 0)) for t in motion]
    result = TemplateMatching().track(TrackingProblem(frames, makeTarget(frames[0])))
    self.assertLess(errors(result, motion).max(), 1.0)

  def test_noTracking(self):
    frames = [makeVolume(t) for t in breathing(4)]
    result = NoTracking().track(TrackingProblem(frames, makeTarget(frames[0])))
    np.testing.assert_array_equal(result.translations, np.zeros((4, 3)))
    self.assertFalse(result.lowScore.any())

  def test_noTrackingStillFindsTheStart(self):
    volume, start = makeVolume(), np.array([3.0, -5.0, 7.0])
    frames = [cutPlane(makeVolume(start), direction) for direction in (SAGITTAL, CORONAL) * 2]
    result = NoTracking().track(TrackingProblem(frames, makeTarget(volume), referenceVolume=volume))
    self.assertLess(errors(result, start).max(), 1.0)

  def test_cancel(self):
    frames = [makeVolume(t) for t in breathing(4)]
    calls = []
    with self.assertRaises(TrackingCancelled):
      TemplateMatching().track(TrackingProblem(frames, makeTarget(frames[0])),
                               lambda done, count: calls.append((done, count)) or len(calls) < 2)
    self.assertEqual(calls, [(2, 4), (3, 4)])

  def test_inputsThatCannotBeTracked(self):
    volume = makeVolume()
    target = makeTarget(volume)
    sagittal, coronal = cutPlane(volume, SAGITTAL), cutPlane(volume, CORONAL)
    for message, arguments in (
        ("Load the cine images", ([], target)),
        ("target is empty", ([volume], target * 0)),
        ("reference volume", ([sagittal, coronal], target)),
        ("mix of planes and 3D volumes", ([volume, sagittal], target)),
        ("start image must be", ([volume], target, 1)),
        ("corrected image is not", ([volume], target, 0, None, {3: (0, 0, 0)}))):
      with self.subTest(message), self.assertRaisesRegex(TrackingError, message):
        TrackingProblem(*arguments)
    farAway = makeTarget(volume)
    farAway.SetOrigin((500.0, 0.0, 0.0))
    with self.assertRaisesRegex(TrackingError, "not visible in the start image"):
      TemplateMatching().track(TrackingProblem([volume, volume], farAway))

  def test_correlationMapMatchesDirectCalculation(self):
    random = np.random.default_rng(1)
    image, reference = random.normal(50, 10, (14, 16)), random.normal(50, 10, (14, 16))
    mask = np.zeros((14, 16), bool)
    mask[4:9, 5:12] = True
    scores = correlationMap(reference, mask, image, (3, 4))
    self.assertEqual(scores.shape, (7, 9))
    for dy, dx in ((0, 0), (-3, 4), (2, -4)):
      moved = image[4 + dy:9 + dy, 5 + dx:12 + dx]
      expected = np.corrcoef(moved.ravel(), reference[mask])[0, 1]
      self.assertAlmostEqual(scores[3 + dy, 4 + dx], expected, places=6)

  def test_registerTracker(self):
    class Custom(Tracker):
      name = "Custom"

    before = availableTrackers()
    self.assertEqual(list(before), ["Template matching", "Image registration", "No tracking"])
    registerTracker(Custom)
    self.addCleanup(lambda: __import__("CineTrackLib.trackers").trackers._trackers.pop("Custom"))
    self.assertIs(availableTrackers()["Custom"], Custom)


if __name__ == "__main__":
  unittest.main()
