#include <cmath>
#include <vector>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <fstream>
#include <dispatch/dispatch.h>
using namespace std; struct V{double x,y,z;V operator+(V a)const{return{x+a.x,y+a.y,z+a.z};} V operator*(double a)const{return{x*a,y*a,z*a};}};V norm(V a){return a*(1/sqrt(a.x*a.x+a.y*a.y+a.z*a.z));}V cross(V a,V b){return{a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
const double pi=M_PI; double cx[2],cy[2],k[2],mult[2]; double m[9]; V partner(V a){return{m[0]*a.x+m[1]*a.y+m[2]*a.z,m[3]*a.x+m[4]*a.y+m[5]*a.z,m[6]*a.x+m[7]*a.y+m[8]*a.z};}
float tab[20001]; struct P{float u,v;};P uv(V a,int l){float z=std::max(0.,std::min(19999.999,(a.z+1)*10000));int i=z;float f=(tab[i]+(z-i)*(tab[i+1]-tab[i]))*k[l]*mult[l];return{float(cx[l]+a.x*f),float(cy[l]+a.y*f)};}
void sample(const unsigned char* data, P p, int size, int stride, float* color) {
    float u = fmin(size - 1.01, fmax(0., double(p.u)));
    float v = fmin(size - 1.01, fmax(0., double(p.v)));
    int x = u, y = v;
    u -= x;
    v -= y;
    const auto* top = data + stride * y + 3 * x;
    const auto* bottom = top + stride;
    for (int channel = 0; channel < 3; ++channel) {
        color[channel] = (1 - v) * (top[channel] * (1 - u) + top[channel + 3] * u)
                         + v * (bottom[channel] * (1 - u) + bottom[channel + 3] * u);
    }
}
string quote(const string& a){string s="'";for(char c:a){if(c=='\'')s+="'\\''";else s+=c;}return s+"'";}
int main(int argc, char** argv) {
    if (argc != 9 && argc != 11 && argc != 12) return 2;
    const bool packed = argc == 12;
    if (packed && (string(argv[11]) != "packed" || string(argv[4]) != argv[5])) return 2;
    const int width = atoi(argv[1]);
    const int height = atoi(argv[2]);
    const int frames = atoi(argv[3]);
    if (height <= 0 || width != 2LL * height || width > 5760 || frames <= 0 || frames > 100000) return 2;
    const string seek = argc >= 11 ? argv[9] : "0";
    const string ffmpeg = argc >= 11 ? argv[10] : "ffmpeg";

    ifstream lens(argv[8]);
    for (int i = 0; i < 2; ++i) {
        lens >> cx[i] >> cy[i] >> k[i] >> mult[i];
        if (!lens || k[i] <= 0 || mult[i] <= 0) return 8;
    }
    ifstream matrix(argv[6]);
    for (double& value : m) matrix >> value;
    if (!matrix) return 8;

    ifstream gravity(argv[7]);
    vector<array<double, 3>> path(frames);
    for (auto& down : path) {
        if (!(gravity >> down[0] >> down[1] >> down[2])) {
            fprintf(stderr, "Gravity data ended before the requested frame count\n");
            return 9;
        }
    }
    gravity >> ws;
    if (!gravity.eof()) {
        fprintf(stderr, "Gravity data contains extra rows for the requested frame count\n");
        return 9;
    }

    for (int i = 0; i <= 20000; ++i) {
        double z = min(.99999999, max(-.99999999, i / 10000. - 1));
        auto poly = [](double t) { return t * (.024134 + t * (-7.4557e-5 + t * (2.0846e-6 - 1.4576e-8 * t))); };
        tab[i] = poly(acos(z) * 180 / pi) / poly(100) / sqrt(1 - z * z);
    }
    vector<double> sin_lon(width), cos_lon(width), sin_lat(height), cos_lat(height);
    for (int x = 0; x < width; ++x) {
        const double lon = ((x + .5) / width - .5) * 2 * pi;
        sin_lon[x] = sin(lon);
        cos_lon[x] = cos(lon);
    }
    for (int y = 0; y < height; ++y) {
        const double lat = ((y + .5) / height - .5) * pi;
        sin_lat[y] = sin(lat);
        cos_lat[y] = cos(lat);
    }
    const double* sn = sin_lon.data();
    const double* cn = cos_lon.data();
    const double* sl = sin_lat.data();
    const double* cl = cos_lat.data();

    FILE* feeds[2] = {};
    for (int i = 0; i < (packed ? 1 : 2); ++i) {
        const string command = quote(ffmpeg) + " -nostdin -v error -threads 3 -seek_timestamp 1 -ss " + quote(seek)
            + " -i " + quote(argv[4 + i]) + " -map 0:v:0 -frames:v " + to_string(frames)
            + " -an -fps_mode passthrough -pix_fmt rgb24 -f rawvideo -";
        feeds[i] = popen(command.c_str(), "r");
        if (!feeds[i]) {
            if (i) pclose(feeds[0]);
            return 5;
        }
    }
    const int lens_size = packed ? 1920 : 2880;
    const int stride = lens_size * (packed ? 6 : 3);
    vector<unsigned char> a(lens_size * stride), b(packed ? 0 : a.size()), output(width * height * 3);
    // Packed ONE X frames place the equivalent of _10 on the right.
    const auto* lens10 = packed ? a.data() + lens_size * 3 : a.data();
    const auto* lens00 = packed ? a.data() : b.data();
    auto* out = output.data();
    int result = 0;
    for (int frame = 0; frame < frames; ++frame) {
        if (fread(a.data(), 1, a.size(), feeds[0]) != a.size()
                || (!packed && fread(b.data(), 1, b.size(), feeds[1]) != b.size())) {
            fprintf(stderr, "Lens decoder ended at preview or master frame %d\n", frame);
            result = 3;
            break;
        }
        const auto down = path[frame];
        const V dn = norm({down[0], down[1], down[2]});
        const V aim = fabs(dn.z) > .9999 ? V{0, -1, 0} : V{0, 0, -1};
        const V rt = norm(cross(dn, aim));
        const V fw = norm(cross(rt, dn));
        dispatch_apply(height, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t row) {
            const V v0 = dn * sl[row], v1 = rt * cl[row], v2 = fw * cl[row];
            for (int x = 0; x < width; ++x) {
                const V direction = v0 + v1 * sn[x] + v2 * cn[x];
                const V other = partner(direction);
                const float blend = fmax(0, fmin(1, (direction.z - other.z) / .126 + .5));
                float first[3] = {}, second[3] = {};
                if (blend > 0) sample(lens10, uv(direction, 0), lens_size, stride, first);
                if (blend < 1) sample(lens00, uv(other, 1), lens_size, stride, second);
                for (int channel = 0; channel < 3; ++channel) {
                    out[3 * (row * width + x) + channel] = first[channel] * blend + second[channel] * (1 - blend) + .5;
                }
            }
        });
        if (frame % 50 == 0) fprintf(stderr, "frame %d\n", frame);
        if (fwrite(out, 1, output.size(), stdout) != output.size()) {
            result = 4;
            break;
        }
    }
    const int left_status = pclose(feeds[0]);
    const int right_status = packed ? 0 : pclose(feeds[1]);
    return result ? result : (left_status || right_status ? 6 : 0);
}
