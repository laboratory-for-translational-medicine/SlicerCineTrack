cmake_minimum_required(VERSION 3.22.1)

project(SlicerCineTrack)

#-----------------------------------------------------------------------------
# Extension meta-information
set(EXTENSION_HOMEPAGE "https://slicercinetrack.github.io/")
set(EXTENSION_CATEGORY "Sequences")
set(EXTENSION_CONTRIBUTORS "Elodie Lugez (Toronto Metropolitan University), \
                            HaPhan Tran (Toronto Metropolitan University), \
                            Fabyan Mikhael (Toronto Metropolitan University), \
                            Mubariz Afzal (Toronto Metropolitan University), \
                            Teo Mesrkhani (Toronto Metropolitan University), \
                            Jacqueline Banh (Toronto Metropolitan University), \
                            Nicholas Caro Lopez (Toronto Metropolitan University), \
                            Venkat Guru Prasad (Toronto Metropolitan University), \
                            Sayeed Jalil (Toronto Metropolitan University), \
                            Homa Ahmadinoori (Toronto Metropolitan University)")
set(EXTENSION_DESCRIPTION "Track a target, such as a tumour, through a series of 2D or 3D medical images over time. Play the result on the images, correct it by hand, and compare it with other tracking results.")
set(EXTENSION_ICONURL "https://raw.githubusercontent.com/slicercinetrack/slicercinetrack.github.io/main/resources/SlicerCineTrack_logo.png")
set(EXTENSION_SCREENSHOTURLS "https://raw.githubusercontent.com/laboratory-for-translational-medicine/SlicerCineTrack/main/Screenshots/compare-results.png https://raw.githubusercontent.com/slicercinetrack/slicercinetrack.github.io/main/resources/screenshots/ST_Document1.png https://raw.githubusercontent.com/slicercinetrack/slicercinetrack.github.io/main/resources/screenshots/ST_Document2.png https://raw.githubusercontent.com/slicercinetrack/slicercinetrack.github.io/main/resources/screenshots/ST_Document3.png https://raw.githubusercontent.com/slicercinetrack/slicercinetrack.github.io/main/resources/screenshots/ST_Document5.png")
set(EXTENSION_DEPENDS "NA") # Specified as a list or "NA" if no dependencies

#-----------------------------------------------------------------------------
# Extension dependencies
find_package(Slicer REQUIRED)
include(${Slicer_USE_FILE})

#-----------------------------------------------------------------------------
# Extension modules
add_subdirectory(Track)
## NEXT_MODULE

#-----------------------------------------------------------------------------
include(${Slicer_EXTENSION_GENERATE_CONFIG})
include(${Slicer_EXTENSION_CPACK})
