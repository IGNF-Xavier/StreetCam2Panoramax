"""Taches d'arriere-plan (QgsTask) : le reseau et les images ne bloquent jamais l'interface."""
from __future__ import annotations

import sys
from typing import Callable

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import pyqtSignal


class FuncTask(QgsTask):
    """Execute `func(task)` dans un thread ; `on_done(result, error)` est appele dans le thread principal.

    `func` peut appeler `task.log(texte)`, `task.report(fait, total)` et tester `task.cancelled()`.
    """

    message = pyqtSignal(str)
    claim = pyqtSignal(str)  # adresse a ouvrir dans le navigateur (connexion)

    def __init__(self, description: str, func: Callable, on_done: Callable, on_message: Callable = None,
                 silent: bool = False):
        flags = QgsTask.Flag.CanCancel
        if silent:  # suivi periodique : ni notification ni ligne dans le gestionnaire de taches
            flags |= getattr(QgsTask, "Hidden", 0) | getattr(QgsTask, "Silent", 0)
        super().__init__(description, flags)
        self._func, self._on_done = func, on_done
        self.result, self.error = None, None
        if on_message:
            self.message.connect(on_message)

    def log(self, text: str) -> None:
        self.message.emit(text)

    def report(self, done: int, total: int) -> None:
        if total:
            self.setProgress(100.0 * done / total)

    def cancelled(self) -> bool:
        return self.isCanceled()

    def run(self) -> bool:
        try:
            self.result = self._func(self)
            return True
        except Exception as e:  # remonte au thread principal via finished()
            self.error = e
            return False

    def finished(self, ok: bool) -> None:
        self._on_done(self.result, self.error)


_alive = set()  # references : sans elles, Python peut detruire la tache en cours


def keep_until_exit(*objects) -> None:
    """Au dechargement, une tache annulee tourne encore un moment et se sert de son contexte : le liberer ferait
    planter QGIS. Ces quelques objets sont gardes hors du plugin (dont les modules sont, eux, decharges)."""
    sys.__dict__.setdefault("_streetcam2panoramax_orphans", []).append(objects)


def start(task: FuncTask) -> FuncTask:
    _alive.add(task)
    done = task._on_done

    def wrapped(result, error, _t=task):
        _alive.discard(_t)
        done(result, error)

    task._on_done = wrapped
    QgsApplication.taskManager().addTask(task)
    return task
