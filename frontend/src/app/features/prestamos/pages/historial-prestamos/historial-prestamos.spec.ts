import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import { HistorialPrestamosComponent } from './historial-prestamos';

describe('Historial de préstamos', () => {
  function iniciar() {
    TestBed.configureTestingModule({
      imports: [HistorialPrestamosComponent],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(HistorialPrestamosComponent);
    const http = TestBed.inject(HttpTestingController);
    const raiz = fixture.nativeElement as HTMLElement;
    const formulario = raiz.querySelector<HTMLFormElement>('.search-form')!;
    const entrada = formulario.querySelector<HTMLInputElement>('input')!;
    const buscar = formulario.querySelector<HTMLButtonElement>('button[type=submit]')!;

    function escribir(termino: string) {
      entrada.value = termino;
      entrada.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function responder(q: string | null, estado: string, pagina: number) {
      const peticion = http.expectOne(req => req.url.endsWith('/prestamos/'));
      expect(peticion.request.method).toBe('GET');
      const params = new URLSearchParams(peticion.request.urlWithParams.split('?')[1]);
      expect(params.get('q')).toBe(q);
      expect(params.get('estado')).toBe(estado);
      expect(params.get('page')).toBe(String(pagina));
      peticion.flush({
        count: 21, next: null, previous: null, results: [],
        resumen: { total: 21, en_prestamo: 14, vencidos: 7, devueltos: 0 },
      });
      fixture.detectChanges();
    }

    fixture.detectChanges();
    responder(null, 'todos', 1);
    return { fixture, http, raiz, formulario, buscar, escribir, responder };
  }

  afterEach(() => TestBed.resetTestingModule());

  it('evita la navegación nativa al pulsar Buscar y conserva el filtro aplicado', () => {
    const { fixture, http, raiz, formulario, buscar, escribir, responder } = iniciar();
    const estado = raiz.querySelector<HTMLSelectElement>('#estado-prestamos')!;
    estado.value = 'vencidos';
    estado.dispatchEvent(new Event('change', { bubbles: true }));
    responder(null, 'vencidos', 1);

    fixture.componentInstance.paginaSiguiente();
    responder(null, 'vencidos', 2);
    escribir('  José & Ana + #  ');
    let envio: Event | undefined;
    formulario.addEventListener('submit', evento => { envio = evento; }, { once: true });
    buscar.click();
    expect(envio?.defaultPrevented).toBe(true);
    responder('José & Ana + #', 'vencidos', 1);

    escribir('borrador sin enviar');
    fixture.componentInstance.paginaSiguiente();
    responder('José & Ana + #', 'vencidos', 2);
    raiz.querySelector<HTMLButtonElement>('.refresh-button')!.click();
    responder('José & Ana + #', 'vencidos', 2);
    raiz.querySelector<HTMLButtonElement>('.text-button')!.click();
    responder(null, 'todos', 1);
    expect(formulario.querySelector('input')!.value).toBe('');
    http.verify();
  });

  it('procesa el submit del formulario que también usa el navegador al pulsar Enter', () => {
    const { http, formulario, escribir, responder } = iniciar();
    escribir(' BT-03-01 ');
    const envio = new Event('submit', { bubbles: true, cancelable: true });
    formulario.dispatchEvent(envio);
    expect(envio.defaultPrevented).toBe(true);
    responder('BT-03-01', 'todos', 1);
    http.verify();
  });
});
