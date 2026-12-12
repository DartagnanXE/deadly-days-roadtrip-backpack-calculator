// Gemeinsamer Header fuer ooz (https://github.com/powzix/ooz, Commit 0503806), GPLv3 oder spaeter.
// Angepasst: ein Header fuer MSVC (Windows-DLL) und GCC (Tests unter Linux); Export-Makro OOZ_EXPORT.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdint.h>

#ifdef _MSC_VER
#include "targetver.h"
#define _CRT_SECURE_NO_WARNINGS 1
#include <intrin.h>
#include <Windows.h>
#pragma warning (disable: 4244)
#define OOZ_EXPORT __declspec(dllexport)
typedef unsigned __int64 uint64;
typedef signed __int64 int64;
#else
#include <x86intrin.h>
#define OOZ_EXPORT __attribute__((visibility("default")))
typedef uint64_t uint64;
typedef int64_t int64;
#define __forceinline inline __attribute__((always_inline))
#define __int64 long long
static inline unsigned char _BitScanReverse(unsigned long *i, uint32_t m){ if(!m) return 0; *i=31-__builtin_clz(m); return 1; }
static inline unsigned char _BitScanForward(unsigned long *i, uint32_t m){ if(!m) return 0; *i=__builtin_ctz(m); return 1; }
#define _byteswap_ulong __builtin_bswap32
#define _byteswap_uint64 __builtin_bswap64
#define _byteswap_ushort __builtin_bswap16
#ifndef _rotl
static inline uint32_t _rotl_ooz(uint32_t x,int n){return (x<<n)|(x>>(32-n));}
#define _rotl _rotl_ooz
#endif
#ifndef max
#define max(a,b) ((a)>(b)?(a):(b))
#define min(a,b) ((a)<(b)?(a):(b))
#endif
#endif

typedef unsigned char byte;
typedef unsigned char uint8;
typedef unsigned int uint32;
typedef signed int int32;
typedef unsigned short uint16;
typedef signed short int16;
typedef unsigned int uint;
