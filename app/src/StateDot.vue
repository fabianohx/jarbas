<script setup>
// Indicador de estado (proposta B): trabalhando = barras subindo e descendo; espera = laranja respirando;
// esperando a API = barras laranja congeladas; parada = cinza; concluída = contorno cinza.
defineProps({ state: String, apiWait: [String, Number, Boolean] })
</script>

<template>
  <span class="sdot" aria-hidden="true">
    <span v-if="apiWait" class="bars api"><i></i><i></i><i></i></span>
    <span v-else-if="state === 'trabalhando'" class="bars"><i></i><i></i><i></i></span>
    <span v-else class="sq" :class="state"></span>
  </span>
</template>
