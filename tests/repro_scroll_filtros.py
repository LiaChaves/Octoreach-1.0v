"""Reproducao do bug do scroll da janela de Filtros .
A : a janela abria, ela diminuia para ~520px e a roda do mouse
nao rolava mais — nao conseguia ver as secoes de baixo. Alem disso o
texto da secao 2 ficava numa linha so, cortado na direita."""
import sys, tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk


def main():
    import customtkinter as ctk
    from database import Database
    import Main as app

    ctk.set_appearance_mode("dark")
    tmp = tempfile.mkdtemp()
    db = Database(pathlib.Path(tmp) / "octoreach.db")
    raiz = ctk.CTk()
    raiz.withdraw()
    pai = tk.Toplevel(raiz)
    pai.db = db
    jan = app.FiltrosWindow(pai)
    raiz.update()
    print("abriu: janela", jan.winfo_width(), "x", jan.winfo_height())

    # Desc2: qual o wraplength e quantas linhas ele ocupa?
    desc2 = jan._desc_labels[2]
    print("desc2 wraplength:", desc2.cget("wraplength"),
          "| altura:", desc2.winfo_height(),
          "| largura pedida:", desc2.winfo_reqwidth())

    # Simula ela diminuindo a janela para ~520px (como no video).
    jan.geometry("520x500")
    raiz.update()
    raiz.update_idletasks()
    print("depois de diminuir para 520x500: janela",
          jan.winfo_width(), "x", jan.winfo_height())
    print("frame largura:", jan._frame_filtros.winfo_width())
    print("desc2 wraplength:", desc2.cget("wraplength"),
          "| altura:", desc2.winfo_height(),
          "| largura pedida:", desc2.winfo_reqwidth())
    canvas = jan._frame_filtros._parent_canvas
    print("scrollregion:", canvas.cget("scrollregion"),
          "| yview:", canvas.yview())

    # A roda do mouse em cima de um rotulo rola a janela?
    # (Button-5 = roda para BAIXO; Button-4 e para cima e, no topo,
    # nao tem para onde ir — o primeiro teste usava Button-4 e por
    # isso nao mexia mesmo com o scroll certo.)
    antes = canvas.yview()[0]
    desc2.event_generate("<Button-5>")
    raiz.update()
    print("roda p/ baixo em cima do rotulo: yview", antes, "->",
          canvas.yview()[0])

    # E em cima do canvas?
    canvas.event_generate("<Button-5>")
    raiz.update()
    print("roda p/ baixo em cima do canvas: yview ->", canvas.yview()[0])

    # Da para chegar no fim (secao 4)?
    canvas.yview_moveto(1.0)
    raiz.update()
    print("yview_moveto(1.0):", canvas.yview(),
          "| scrollregion:", canvas.cget("scrollregion"))
    print("botao Aplicar visivel?",
          jan._frame_filtros.winfo_height())
    jan.destroy()
    raiz.destroy()


if __name__ == "__main__":
    main()
