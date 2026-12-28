"""
Tracking algorithms.

To add one, subclass Tracker, implement findShift() (or track() for a different kind of method), and
pass the class to registerTracker().
"""

from itertools import product

import numpy as np
import SimpleITK as sitk

from CineTrackLib.problem import TrackingCancelled, TrackingError, TrackingResult, \
  axisDirections, extendPlane, thinAxis

# Limits the time and memory per image. A larger region is sampled more coarsely
MAX_REGION_VOXELS = 1_000_000
MIN_TARGET_VOXELS = 20
# A match must cover at least this share of the target region
MIN_OVERLAP = 0.6
# An image is marked when its score is below this share of the median score
LOW_SCORE_RATIO = 0.8
START_SEARCH_ROUNDS = 3
# The registration refines a template match by up to this distance in mm. A longer move is an error
MAX_REFINEMENT = 3.0

_trackers = {}


def registerTracker(trackerClass):
  _trackers[trackerClass.name] = trackerClass
  return trackerClass


def availableTrackers():
  """Return the tracker classes by name, in the order they were registered."""
  return dict(_trackers)


class Tracker:
  """
  Follows the target by translation. Every image is compared with the reference or with an image that
  the user corrected, never with the previous image, so errors do not add up over time.

  :param searchDistance: how far the target can move between two images, in mm
  :param margin: how much of the surroundings of the target is compared too, in mm
  """
  name = ""
  description = ""

  def __init__(self, searchDistance=15.0, margin=5.0):
    self.searchDistance = float(searchDistance)
    self.margin = float(margin)

  def findShift(self, reference, mask, image, spacing):
    """
    Find how far the target moved between two arrays that cover the same region.
    :param reference: the region as it looks in the reference
    :param mask: True where the reference is to be compared
    :param image: the region in the current image. NaN outside the image
    :param spacing: voxel size in mm, one value per array axis
    :return: shift in mm per array axis, and a match score up to 1
    """
    raise NotImplementedError

  def findStartShift(self, reference, mask, image, spacing):
    """Like findShift(), for the search of the start position in a reference volume."""
    return self.findShift(reference, mask, image, spacing)

  def track(self, problem, progress=None):
    """
    :param progress: called as progress(number of finished images, number of images) after each
      image. The run stops if it returns False
    """
    run = _Run(self, problem, progress)
    return run.execute()


class _Run:
  """
  One run of a tracker.

  "shift" moves the reference image to the current image. "offset" moves the target to its place in
  the reference image. Their sum moves the target to its place in the current image.

  The places that are known, in the start image and in the corrected images, are the anchors. Each
  image is tracked from the anchor that is nearest in time, and compared with the reference and with
  that anchor. The better match counts.
  """

  def __init__(self, tracker, problem, progress):
    self.tracker = tracker
    self.problem = problem
    self.progress = progress
    # Images that show the target, each with its shift
    self.templates = [(problem.reference, np.zeros(3))]
    self.target = _cropToTarget(problem.target, tracker.margin)
    self.targetCorners = _targetCorners(self.target)

  def execute(self):
    problem = self.problem
    count, start = len(problem.frames), problem.startIndex
    startShift, self.offset = self._findStart()

    shifts, scores = np.zeros((count, 3)), np.full(count, np.nan)
    shifts[start], scores[start] = self._match(start, startShift)
    if not problem.hasReferenceVolume:
      shifts[start] = 0
    if np.isnan(scores[start]):
      raise TrackingError("The target is not visible in the start image.")

    for index, place in problem.corrections.items():
      if index != start:
        shifts[index], scores[index] = place - self.offset, 1.0

    finished = len({start, *problem.corrections})
    for anchor, order in _splitAtAnchors({start, *problem.corrections}, count):
      # A plane does not show the target in the other plane directions, so the reference volume stays
      # the only template if there is one
      if anchor != start and not problem.hasReferenceVolume:
        self.templates[1:] = [(extendPlane(problem.frames[anchor]), shifts[anchor])]
      else:
        self.templates[1:] = []
      # The last reliable position, so that a lost target can be found again where it disappeared
      searchFrom, seen = shifts[anchor], {}
      for index in order:
        shifts[index], scores[index] = self._match(index, searchFrom)
        direction = problem.planeDirections[index]
        usual = np.nanmedian(seen.setdefault(direction, []) + [scores[index]])
        if scores[index] >= LOW_SCORE_RATIO * usual:
          searchFrom = shifts[index]
        seen[direction].append(scores[index])
        finished += 1
        if self.progress and self.progress(finished, count) is False:
          raise TrackingCancelled()

    return TrackingResult(
      algorithm=self.tracker.name,
      translations=shifts + self.offset,
      scores=scores,
      lowScore=_findLowScores(scores, problem.planeDirections),
      corrected=np.isin(np.arange(count), list(problem.corrections)),
      parameters={"searchDistance": self.tracker.searchDistance, "margin": self.tracker.margin,
                  "startImage": start + 1})

  def _findStart(self):
    """Return the shift of the reference at the start image, and the offset of the target."""
    problem = self.problem
    given = problem.corrections.get(problem.startIndex)
    self.offset = np.zeros(3)
    if not problem.hasReferenceVolume:
      return np.zeros(3), np.zeros(3) if given is None else given

    # A plane shows no motion along its normal, so use the nearest image of every direction. The start
    # image comes last, because the target can already be somewhere else in the other images
    nearest = {}
    for index in sorted(range(len(problem.frames)), key=lambda i: abs(i - problem.startIndex)):
      nearest.setdefault(problem.planeDirections[index], index)
    shift = np.zeros(3) if given is None else given
    for _ in range(START_SEARCH_ROUNDS):
      for index in reversed(nearest.values()):
        shift, _score = self._match(index, shift, self.tracker.findStartShift)
    return shift, np.zeros(3) if given is None else given - shift

  def _match(self, index, shift, findShift=None):
    """Return the new shift and score. The shift stays the same if the target is not in the image."""
    findShift = findShift or self.tracker.findShift
    frame = self.problem.frames[index]
    region = self._searchRegion(frame, shift + self.offset)
    if region is None:
      return shift, np.nan

    thin = thinAxis(region)
    axes = [axis for axis in (2, 1, 0) if axis != thin]  # array axes are in reverse order
    spacing = [region.GetSpacing()[axis] for axis in axes]
    toTarget = sitk.TranslationTransform(3, (-shift - self.offset).tolist())
    arrays = [_sample(frame, region, sitk.Transform(), sitk.sitkLinear, np.nan),
              _sample(self.target, region, toTarget, sitk.sitkNearestNeighbor, 0) > 0]
    for template, templateShift in self.templates:
      toTemplate = sitk.TranslationTransform(3, (templateShift - shift).tolist())
      arrays.append(_sample(template, region, toTemplate, sitk.sitkLinear, np.nan))
    if thin is not None:
      arrays = [array.squeeze(2 - thin) for array in arrays]
    image, target, *references = arrays

    bestMove, bestScore = None, np.nan
    for reference in references:
      mask = target & np.isfinite(reference)
      if mask.sum() < MIN_TARGET_VOXELS:
        continue
      move, score = findShift(np.nan_to_num(reference), mask, image, spacing)
      if not np.isnan(score) and (bestMove is None or score > bestScore):
        bestMove, bestScore = move, score
    if bestMove is None:
      return shift, np.nan
    directions = axisDirections(region)
    return shift + sum(m * directions[axis] for m, axis in zip(bestMove, axes)), bestScore

  def _searchRegion(self, frame, translation):
    """Return an empty image that covers the target and the search distance around it."""
    corners = np.array([frame.TransformPhysicalPointToContinuousIndex((c + translation).tolist())
                        for c in self.targetCorners])
    spacing, size = np.array(frame.GetSpacing()), np.array(frame.GetSize())
    border = self.tracker.searchDistance / spacing + 1
    first = np.clip(np.floor(corners.min(0) - border), 0, size - 1)
    last = np.clip(np.ceil(corners.max(0) + border), 0, size - 1)
    if np.any(corners.max(0) < -0.5) or np.any(corners.min(0) > size - 0.5):
      return None

    voxels, step = last - first + 1, np.ones(3)
    while np.prod(np.ceil(voxels / step)) > MAX_REGION_VOXELS:
      step[np.argmin(np.where(voxels / step > 1, spacing * step, np.inf))] += 1
    region = sitk.Image(np.ceil(voxels / step).astype(int).tolist(), sitk.sitkUInt8)
    region.SetSpacing((spacing * step).tolist())
    region.SetDirection(frame.GetDirection())
    region.SetOrigin(frame.TransformContinuousIndexToPhysicalPoint(first.tolist()))
    return region


def _splitAtAnchors(anchors, count):
  """
  Share the other images out over the anchors, each to the nearest one.
  :return: list of (anchor, indices of its images on one side, from near to far)
  """
  anchors, orders = sorted(anchors), []
  for previous, anchor, following in zip([None] + anchors, anchors, anchors[1:] + [None]):
    first = 0 if previous is None else (previous + anchor) // 2 + 1
    last = count - 1 if following is None else (anchor + following) // 2
    orders += [(anchor, range(anchor + 1, last + 1)), (anchor, range(anchor - 1, first - 1, -1))]
  return orders


def _sample(image, region, transform, interpolator, outside):
  return sitk.GetArrayFromImage(sitk.Resample(image, region, transform, interpolator, outside))


def _cropToTarget(target, margin):
  """Grow the target by the margin and cut away the empty part of the image."""
  radius = [0 if size == 1 else int(round(margin / spacing))
            for size, spacing in zip(target.GetSize(), target.GetSpacing())]
  statistics = sitk.LabelShapeStatisticsImageFilter()
  statistics.Execute(target)
  box = statistics.GetBoundingBox(1)
  first = [max(0, box[i] - radius[i]) for i in range(3)]
  last = [min(target.GetSize()[i], box[i] + box[i + 3] + radius[i]) for i in range(3)]
  cropped = sitk.RegionOfInterest(target, [b - a for a, b in zip(first, last)], first)
  return sitk.BinaryDilate(cropped, radius) if any(radius) else cropped


def _targetCorners(target):
  size = target.GetSize()
  return np.array([target.TransformContinuousIndexToPhysicalPoint(corner)
                   for corner in product(*[(-0.5, size[i] - 0.5) for i in range(3)])])


def _findLowScores(scores, planeDirections):
  """Compare each score with the median for its plane direction, because directions differ."""
  directions = np.array(planeDirections)
  low = np.isnan(scores)
  for direction in set(planeDirections):
    group = directions == direction
    if not np.isnan(scores[group]).all():
      low |= group & (scores < LOW_SCORE_RATIO * np.nanmedian(scores[group]))
  return low


@registerTracker
class TemplateMatching(Tracker):
  name = "Template matching"
  description = ("Tries every position within the search distance and keeps the one where the image "
                 "looks most like the target in the start image. A good first choice.")

  def findShift(self, reference, mask, image, spacing):
    reach = [int(np.ceil(self.searchDistance / s)) for s in spacing]
    scores = correlationMap(reference, mask, image, reach)
    best = np.unravel_index(np.argmax(scores), scores.shape)
    if scores[best] <= -1:
      return np.zeros(len(spacing)), np.nan
    position = _refinePeak(scores, best)
    return (position - np.array(reach)) * spacing, float(scores[best])


@registerTracker
class ImageRegistration(Tracker):
  name = "Image registration"
  description = ("Starts from the best place of Template matching, then moves the target in small "
                 "steps while the match gets better. Can be a little more exact for 3D images.")

  def findShift(self, reference, mask, image, spacing):
    start, startScore = TemplateMatching.findShift(self, reference, mask, image, spacing)
    if np.isnan(startScore):
      return start, startScore
    inside = np.isfinite(image)
    fixed, moving, fixedMask, movingMask = (
      _toImage(a, spacing) for a in (reference, np.where(inside, image, 0), mask, inside))

    registration = sitk.ImageRegistrationMethod()
    registration.SetMetricAsCorrelation()
    registration.SetMetricFixedMask(fixedMask)
    registration.SetMetricMovingMask(movingMask)
    registration.SetInterpolator(sitk.sitkLinear)
    registration.SetOptimizerAsRegularStepGradientDescent(
      learningRate=0.5, minStep=0.01, numberOfIterations=50)
    registration.SetInitialTransform(sitk.TranslationTransform(len(spacing), start[::-1].tolist()))
    try:
      transform = registration.Execute(fixed, moving)
    except RuntimeError:  # raised when the target leaves the image during the search
      return start, startScore
    shift = np.array(transform.GetParameters())[::-1]
    if np.linalg.norm(shift - start) > MAX_REFINEMENT:
      return start, startScore
    return shift, float(-registration.GetMetricValue())


@registerTracker
class NoTracking(Tracker):
  name = "No tracking"
  description = ("Keeps the target at its start position. Use it as the reference: an algorithm is "
                 "only useful if it does better than this.")

  def findShift(self, reference, mask, image, spacing):
    return np.zeros(len(spacing)), 1.0

  def findStartShift(self, reference, mask, image, spacing):
    return TemplateMatching.findShift(self, reference, mask, image, spacing)


def correlationMap(reference, mask, image, reach):
  """
  Normalized cross-correlation between the masked reference and the image, for every shift of up to
  reach voxels along each axis. The result has 2 * reach + 1 values per axis, with no shift in the
  middle, and -1 where too little of the target would be inside the image.

  Uses the Fourier transform. See Padfield, Masked object registration in the Fourier domain, IEEE
  Trans Image Process 2012, https://doi.org/10.1109/TIP.2011.2181402
  """
  inside = np.isfinite(image)
  if not inside.any() or not mask.any():
    return np.full([2 * r + 1 for r in reach], -1.0)
  # Values near 0 and 1 keep the rounding errors small
  image = np.where(inside, image - image[inside].mean(), 0) / (image[inside].std() + 1e-9)
  reference = np.where(mask, reference - reference[mask].mean(), 0) / (reference[mask].std() + 1e-9)

  shape = [n + r for n, r in zip(image.shape, reach)]
  axes = tuple(range(image.ndim))
  window = np.ix_(*[np.arange(-r, r + 1) for r in reach])
  transform = lambda a: np.fft.rfftn(a, shape, axes)
  imageTerms = [transform(a) for a in (inside.astype(float), image, image ** 2)]
  referenceTerms = [np.conj(transform(a)) for a in (mask.astype(float), reference, reference ** 2)]

  def total(i, r):
    return np.fft.irfftn(imageTerms[i] * referenceTerms[r], shape, axes)[window]

  count = np.maximum(np.round(total(0, 0)), 1)
  imageSum, referenceSum = total(1, 0), total(0, 1)
  covariance = total(1, 1) - imageSum * referenceSum / count
  variance = (total(2, 0) - imageSum ** 2 / count) * (total(0, 2) - referenceSum ** 2 / count)
  valid = (count >= MIN_OVERLAP * mask.sum()) & (variance > 1e-6 * count ** 2)
  return np.where(valid, covariance / np.sqrt(np.where(valid, variance, 1)), -1.0)


def _refinePeak(scores, best):
  """Fit a parabola through the best score and its neighbours to get a position between voxels."""
  position = np.array(best, float)
  for axis, i in enumerate(best):
    if 0 < i < scores.shape[axis] - 1:
      line = np.take(scores[tuple(slice(None) if a == axis else b for a, b in enumerate(best))],
                     [i - 1, i, i + 1])
      curvature = line[0] - 2 * line[1] + line[2]
      if line.min() > -1 and curvature < 0:
        position[axis] += np.clip(0.5 * (line[0] - line[2]) / curvature, -0.5, 0.5)
  return position


def _toImage(array, spacing):
  image = sitk.GetImageFromArray(array.astype(np.uint8 if array.dtype == bool else np.float32))
  image.SetSpacing([float(s) for s in spacing[::-1]])
  return image
