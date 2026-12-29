cmake_minimum_required(VERSION 3.15)
project(FFmpegWrapper LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_executable(ffmpeg_wrapper ffmpeg_wrapper.cpp)

# The wrapper expects an external `ffmpeg` binary to be on PATH. If you ship a
# static copy, you can add the directory here:
# target_include_directories(ffmpeg_wrapper PRIVATE "${CMAKE_SOURCE_DIR}/../lib/ffmpeg")

