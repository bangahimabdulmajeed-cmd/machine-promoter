// Simple C++ wrapper for FFmpeg command execution.
// This skeleton demonstrates how to invoke FFmpeg with optional hardware
// acceleration flags. It is deliberately minimal – the actual video‑processing
// logic (e.g., concatenation, overlay, voice‑over) should be implemented by the
// caller using the `process_video` function.

#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

/**
 * Build an FFmpeg command line.
 *
 * @param input_path   Path to the source video.
 * @param output_path  Desired output path.
 * @param extra_args   Additional FFmpeg arguments (e.g., filters).
 * @param hwaccel      Optional hardware acceleration tag ("cuda", "qsv", "vaapi",
 *                     or empty for software). The caller can pass an empty
 *                     string to omit acceleration.
 * @return A single command string ready to be passed to `system()`.
 */
std::string build_ffmpeg_command(const std::string& input_path,
                                 const std::string& output_path,
                                 const std::vector<std::string>& extra_args = {},
                                 const std::string& hwaccel = "") {
    std::string cmd = "ffmpeg -y ";

    if (!hwaccel.empty()) {
        // Generic hardware‑acceleration flag. Specific codecs may need
        // additional options (e.g., -c:v h264_nvenc for CUDA).
        cmd += "-hwaccel " + hwaccel + " ";
    }

    cmd += "-i \"" + input_path + "\" ";

    for (const auto& arg : extra_args) {
        cmd += arg + " ";
    }

    cmd += "\"" + output_path + "\"";
    return cmd;
}

/**
 * Execute the constructed command using `std::system`.
 * Returns true on exit code 0.
 */
bool run_ffmpeg(const std::string& command) {
    std::cout << "Running: " << command << std::endl;
    int rc = std::system(command.c_str());
    return rc == 0;
}

// Example entry point – not used in production builds but handy for quick
// testing. Build with: `g++ -std=c++17 ffmpeg_wrapper.cpp -o ffmpeg_wrapper`
int main(int argc, char* argv[]) {
    if (argc < 3) {
        std::cerr << "Usage: ffmpeg_wrapper <input> <output> [hwaccel]" << std::endl;
        return 1;
    }
    std::string input = argv[1];
    std::string output = argv[2];
    std::string accel = (argc > 3) ? argv[3] : "";
    std::string cmd = build_ffmpeg_command(input, output, {}, accel);
    return run_ffmpeg(cmd) ? 0 : 1;
}

