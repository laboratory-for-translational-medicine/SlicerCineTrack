"""
Input and output of a tracking run.

Does not use Slicer, so that the trackers can be tested alone.
All positions and translations are in millimetres, in the DICOM patient coordinate system (LPS).
"""

from dataclasses import dataclass, field

import numpy as np
import SimpleITK as sitk

# Planes whose normals differ by less than about 18 degrees count as the same direction
SAME_DIRECTION_COSINE = 0.95


class TrackingError(ValueError):
  """The inputs cannot be tracked. The message is written for the user."""


class TrackingCancelled(Exception):
  """The user stopped the run."""


@dataclass
class TrackingResult:
  """
  :param translations: one row (X, Y, Z) per image, which moves the target to its place in that image
  :param scores: match score per image, up to 1. NaN where the algorithm has none
  :param lowScore: True for each image whose score is far below the usual score of this run
  :param corrected: True for each image where the user has put the target by hand
  """
  algorithm: str
  translations: np.ndarray
  scores: np.ndarray
  lowScore: np.ndarray
  corrected: np.ndarray
  parameters: dict = field(default_factory=dict)


class TrackingProblem:
  """
  :param frames: SimpleITK images in time order: all 3D volumes, or all planes (one voxel thick)
  :param target: SimpleITK image, not zero inside the target
  :param startIndex: index of the image where tracking starts
  :param referenceVolume: 3D image that the target was outlined on. Leave it out if the target was
    outlined on the start image itself
  :param corrections: {image index: (X, Y, Z)}, the places where the user has put the target by hand.
    Without one for the start image, the tracker searches for the target in the reference volume, or
    uses (0, 0, 0) if there is no reference volume
  """

  def __init__(self, frames, target, startIndex=0, referenceVolume=None, corrections=None):
    if not frames:
      raise TrackingError("Load the cine images first.")
    if not 0 <= startIndex < len(frames):
      raise TrackingError(f"The start image must be between 1 and {len(frames)}.")
    corrections = corrections or {}
    if any(not 0 <= index < len(frames) for index in corrections):
      raise TrackingError("A corrected image is not one of the cine images.")

    self.frames = [toScalarImage(frame) for frame in frames]
    self.startIndex = startIndex
    self.corrections = {index: np.array(place, float) for index, place in corrections.items()}
    self.planeDirections = findPlaneDirections(self.frames)
    self.hasReferenceVolume = referenceVolume is not None

    if self.hasReferenceVolume:
      self.reference = toScalarImage(referenceVolume)
      if thinAxis(self.reference) is not None:
        raise TrackingError("The reference volume must be a 3D image, not a single slice.")
    elif len(set(self.planeDirections)) > 1:
      raise TrackingError("These images show planes in more than one direction. Select the 3D "
                          "reference volume that the target was outlined on.")
    else:
      self.reference = extendPlane(self.frames[startIndex])

    target = sitk.Cast(target != 0, sitk.sitkUInt8)
    if not sitk.GetArrayViewFromImage(target).any():
      raise TrackingError("The target is empty. Outline the target first.")
    self.target = target if self.hasReferenceVolume else extendPlane(target)


def findPlaneDirections(frames):
  """Return one number per frame. Planes with the same direction get the same number."""
  axes = [thinAxis(frame) for frame in frames]
  if all(axis is None for axis in axes):
    return [0] * len(frames)
  if any(axis is None for axis in axes):
    raise TrackingError("The cine images are a mix of planes and 3D volumes. "
                        "Load only one kind of image.")
  normals, directions = [], []
  for frame, axis in zip(frames, axes):
    normal = axisDirections(frame)[axis]
    known = [i for i, n in enumerate(normals) if abs(np.dot(n, normal)) > SAME_DIRECTION_COSINE]
    if not known:
      normals.append(normal)
    directions.append(known[0] if known else len(normals) - 1)
  return directions


def thinAxis(image):
  """Return the axis along which the image is one voxel thick, or None for a 3D volume."""
  axes = [axis for axis, size in enumerate(image.GetSize()) if size == 1]
  if len(axes) > 1:
    raise TrackingError("An image has only one row or one column.")
  return axes[0] if axes else None


def axisDirections(image):
  """Return the direction in space of each image axis, one row per axis."""
  return np.array(image.GetDirection()).reshape(3, 3).T


def toScalarImage(image):
  if image.GetDimension() != 3:
    raise TrackingError("Each file must hold one 2D or 3D image.")
  if image.GetNumberOfComponentsPerPixel() > 1:
    image = sitk.VectorMagnitude(image)
  return sitk.Cast(image, sitk.sitkFloat32)


def extendPlane(image, thickness=1000.0):
  """
  Repeat a plane along its normal, so that it can be sampled at a slightly different depth.
  A 3D volume is returned unchanged.
  """
  axis = thinAxis(image)
  if axis is None:
    return image
  extended = sitk.Tile([image] * 3, [3 if i == axis else 1 for i in range(3)])
  spacing = list(image.GetSpacing())
  spacing[axis] = thickness
  extended.SetSpacing(spacing)
  extended.SetDirection(image.GetDirection())
  extended.SetOrigin((np.array(image.GetOrigin()) - thickness * axisDirections(image)[axis]).tolist())
  return extended
