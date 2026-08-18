#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
照片服务模块 - 门面模式，组合各子服务
遵循单一职责原则：仅负责组合子服务，提供统一接口
实际业务逻辑分布在各子服务中：
  - PhotoQueryService: 查询与数据组装
  - PhotoUploadService: 上传与缩略图
  - PhotoDeleteService: 删除与清理
  - PhotoUpdateService: 元数据更新
  - PhotoTagService: 标签批量操作
  - PhotoCommentService: 评论操作
"""

from typing import Dict, Any, List, Optional
import shutil
import io
import zipfile
from pathlib import Path

from config import DATA_DIR
from db import get_album_by_name, get_photo_by_path, get_db_connection

from services.photo_query_service import PhotoQueryService
from services.photo_upload_service import PhotoUploadService
from services.photo_delete_service import PhotoDeleteService
from services.photo_update_service import PhotoUpdateService
from services.photo_tag_service import PhotoTagService
from services.photo_comment_service import PhotoCommentService


class PhotoService:
    """照片服务类（门面模式）

    门面只暴露外部路由/处理器需要的统一接口；各子服务的私有 _xxx 方法
    不再通过此门面转发，调用方应直接使用子服务实例。
    """

    def __init__(self):
        self._query_service = PhotoQueryService()
        self._upload_service = PhotoUploadService()
        self._delete_service = PhotoDeleteService()
        self._update_service = PhotoUpdateService(query_service=self._query_service)
        self._tag_service = PhotoTagService(delete_service=self._delete_service)
        self._comment_service = PhotoCommentService()

    # ===== 查询相关（委托给 PhotoQueryService）=====

    def get_photo_count(self, album_id: Optional[str] = None) -> Dict[str, Any]:
        """获取照片数量统计"""
        return self._query_service.get_photo_count(album_id)

    def get_album_years(self, album_id: str) -> Dict[str, Any]:
        """获取相册的年份列表及各年份照片数"""
        return self._query_service.get_album_years(album_id)

    def get_photos(self, filters: Dict[str, Any] = None) -> Dict[str, Any]:
        """获取照片列表（支持筛选和分页）"""
        return self._query_service.get_photos(filters)

    def get_photo_detail(self, photo_id: int) -> Dict[str, Any]:
        """获取单张照片详情（含标签和评论）"""
        return self._query_service.get_photo_detail(photo_id)

    # ===== 上传相关（委托给 PhotoUploadService）=====

    def upload_photos(self, album_name: str, new_album_name: str, tags: List[str],
                      file_items: List[Dict[str, Any]], create_time_str: str,
                      width: str, height: str, file_size: str,
                      thumbnail_item: Optional[Dict[str, Any]],
                      duration: str = '') -> List[Dict[str, str]]:
        """上传照片"""
        return self._upload_service.upload_photos(
            album_name, new_album_name, tags, file_items,
            create_time_str, width, height, file_size,
            thumbnail_item, duration
        )

    # ===== 删除相关（委托给 PhotoDeleteService）=====

    def delete_photo(self, path_key_or_id) -> None:
        """删除单张照片"""
        self._delete_service.delete_photo(path_key_or_id)

    def batch_delete(self, path_keys: List[str]) -> Dict[str, Any]:
        """批量删除照片"""
        return self._delete_service.batch_delete(path_keys)

    # ===== 更新相关（委托给 PhotoUpdateService）=====

    def update_photo(self, path_key: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """更新照片元数据"""
        return self._update_service.update_photo(path_key, data)

    # ===== 标签相关（委托给 PhotoTagService）=====

    def batch_tag(self, path_keys: List[str], tags: List[str]) -> Dict[str, Any]:
        """批量打标签"""
        return self._tag_service.batch_tag(path_keys, tags)

    def batch_clear_tags(self, path_keys: List[str]) -> Dict[str, Any]:
        """批量清空标签"""
        return self._tag_service.batch_clear_tags(path_keys)

    # ===== 评论相关（委托给 PhotoCommentService）=====

    def get_comments(self, photo_id: int) -> List[Dict[str, Any]]:
        """获取照片评论列表"""
        return self._comment_service.get_comments(photo_id)

    def add_comment(self, photo_id: int, text: str) -> int:
        """添加评论"""
        return self._comment_service.add_comment(photo_id, text)

    def delete_comment(self, comment_id: int) -> None:
        """删除评论"""
        self._comment_service.delete_comment(comment_id)

    # ===== 批量下载（打包 zip 返回字节流）=====

    def batch_download(self, path_keys: List[str]) -> bytes:
        """批量打包照片源文件为 zip，返回 bytes"""
        if not path_keys:
            raise ValueError('未选择照片')

        buf = io.BytesIO()
        conn = get_db_connection()
        try:
            album_cache: Dict[str, Optional[int]] = {}
            added_names: Dict[str, int] = {}

            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
                for path_key in path_keys:
                    parts = path_key.split('/')
                    if len(parts) != 3:
                        continue
                    album_name, year, filename = parts

                    if album_name not in album_cache:
                        album = get_album_by_name(album_name, conn=conn)
                        album_cache[album_name] = album['id'] if album else None
                    album_id = album_cache[album_name]
                    if not album_id:
                        continue

                    photo = get_photo_by_path(album_id, year, filename, conn=conn)
                    if not photo:
                        continue

                    src = DATA_DIR / album_name / year / filename
                    if not src.exists():
                        continue

                    arcname = filename
                    if arcname in added_names:
                        added_names[arcname] += 1
                        stem = Path(filename).stem
                        suffix = Path(filename).suffix
                        arcname = f"{stem}_{added_names[arcname]}{suffix}"
                    else:
                        added_names[arcname] = 0

                    zf.write(str(src), arcname)
        finally:
            conn.close()

        return buf.getvalue()

    # ===== 批量复制到系统剪贴板（Finder / Explorer 可粘贴）=====

    def batch_copy_to_clipboard(self, path_keys: List[str]) -> Dict[str, Any]:
        """批量将照片源文件写入系统剪贴板（macOS Finder / Windows 资源管理器 可 Cmd+V / Ctrl+V 粘贴）

        - macOS: osascript + AppleScript use framework "AppKit" (NSPasteboard.writeObjects_)
        - Windows: PowerShell + .NET System.Windows.Forms.Clipboard.SetFileDropList
        零额外依赖。返回 {copied, total, missing} 计数。
        """
        if not path_keys:
            raise ValueError('未选择照片')

        import sys

        real_paths: List[str] = []
        for path_key in path_keys:
            parts = path_key.split('/')
            if len(parts) != 3:
                continue
            album_name, year, filename = parts
            src = DATA_DIR / album_name / year / filename
            if src.exists():
                real_paths.append(str(src.resolve()))

        if not real_paths:
            raise ValueError('所选文件在服务器上不存在，可能已被删除或移动')

        total = len(path_keys)
        missing = total - len(real_paths)

        if sys.platform == 'darwin':
            self._copy_clipboard_macos(real_paths)
        elif sys.platform.startswith('win'):
            self._copy_clipboard_windows(real_paths)
        else:
            raise NotImplementedError(
                '复制功能需要在 macOS 或 Windows 上运行服务，'
                f'当前系统 {sys.platform} 不支持操作系统剪贴板'
            )

        return {'copied': len(real_paths), 'total': total, 'missing': missing}

    @staticmethod
    def _copy_clipboard_macos(real_paths: List[str]) -> None:
        import subprocess
        import tempfile
        import os

        script_entries = []
        for p in real_paths:
            escaped = p.replace('\\', '\\\\').replace('"', '\\"')
            script_entries.append(
                "urlsList's addObject_(current application's NSURL's fileURLWithPath_(\""
                + escaped + '"))'
            )

        template = """use framework "AppKit"
use scripting additions

set pb to current application's NSPasteboard's generalPasteboard()
pb's clearContents()

set urlsList to current application's NSMutableArray's array()
{entries}

pb's writeObjects_(urlsList)
return "ok"
"""
        script = template.format(entries='\n'.join(script_entries))

        tmp_path = os.path.join(tempfile.gettempdir(), 'photo_clipboard.scpt')
        try:
            with open(tmp_path, 'w') as f:
                f.write(script)
            result = subprocess.run(
                ['osascript', tmp_path],
                capture_output=True, text=True, timeout=15
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError('操作系统剪贴板超时，请重试')
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        if result.returncode != 0:
            detail = result.stderr.strip()
            raise RuntimeError(
                '写入系统剪贴板失败，请检查系统权限设置'
                + (f'（{detail}）' if detail else '')
            )

    @staticmethod
    def _copy_clipboard_windows(real_paths: List[str]) -> None:
        import subprocess
        import tempfile
        import os

        quoted = []
        for p in real_paths:
            escaped = p.replace('\\', '\\\\').replace("'", "''")
            quoted.append(f"'{escaped}'")

        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms\n"
            "$files = New-Object System.Collections.Specialized.StringCollection\n"
            + "\n".join(f"$files.Add({q}) | Out-Null" for q in quoted) + "\n"
            "[System.Windows.Forms.Clipboard]::SetFileDropList($files)\n"
            "Write-Output 'ok'"
        )

        tmp_path = os.path.join(tempfile.gettempdir(), 'photo_clipboard.ps1')
        try:
            with open(tmp_path, 'w', encoding='utf-8-sig') as f:
                f.write(ps_script)
            result = subprocess.run(
                ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', tmp_path],
                capture_output=True, text=True, timeout=20,
                creationflags=0x08000000 if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError('操作系统剪贴板超时，请重试')
        except FileNotFoundError:
            raise RuntimeError('找不到 PowerShell，无法写入系统剪贴板')
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        if result.returncode != 0 or 'ok' not in result.stdout:
            detail = result.stderr.strip()
            raise RuntimeError(
                '写入系统剪贴板失败，请检查系统权限设置'
                + (f'（{detail}）' if detail else '')
            )
